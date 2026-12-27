from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Sequence

from gi.repository import Gtk, Pango

from ulauncher.ui.preferences.views import SIDEBAR_WIDTH, styled


@dataclass
class SidebarItem:
    """Definition of a sidebar navigation entry."""

    id: str
    icon: Gtk.Widget
    name: str
    on_activate: Callable[[SidebarItem], None]
    description: str | None = None
    status: str | None = None  # Shown as a badge


class SidebarItemRow(Gtk.ListBoxRow):
    def __init__(self, item: SidebarItem) -> None:
        super().__init__()
        self.item = item


class FooterActionRow(Gtk.ListBoxRow):
    def __init__(self, callback: Callable[[Gtk.Widget], None]) -> None:
        super().__init__()
        self.callback = callback


class SidebarLayout(Gtk.Box):
    """Reusable layout with left sidebar navigation and right content area."""

    def __init__(self, *, footer_actions: list[tuple[str, str, Callable[[Gtk.Widget], None]]]) -> None:
        """Initialize the sidebar layout.

        Args:
            footer_actions: List of (label, icon_name, callback) tuples for footer action rows
        """
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, hexpand=True, halign=Gtk.Align.FILL)

        # Create left sidebar
        self.sidebar = styled(
            Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=0,
                hexpand=False,
                halign=Gtk.Align.START,
                width_request=SIDEBAR_WIDTH,
            ),
            "sidebar",
        )

        # Scrolled window for main list
        scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.listbox.set_activate_on_single_click(True)
        self.listbox.connect("row-selected", self._on_sidebar_item_selected)
        scrolled.add(self.listbox)
        self.sidebar.pack_start(scrolled, True, True, 0)

        divider = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        self.sidebar.pack_start(divider, False, False, 0)
        self.sidebar.pack_start(self._create_footer_actions(footer_actions), False, False, 0)

        self._rows_by_id: dict[str, SidebarItemRow] = {}
        self._empty_placeholder_builder: Callable[[], Gtk.Widget] | None = None

        self.pack_start(self.sidebar, False, False, 0)

        # Vertical separator
        separator = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        self.pack_start(separator, False, False, 0)

        # Right side - content view
        self.content_view = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, halign=Gtk.Align.FILL)
        self.pack_start(self.content_view, True, True, 0)

    def set_items(self, items: Sequence[SidebarItem], active_item_id: str | None = None) -> None:
        """Render sidebar items inside the layout, and select the active one, or the first if it isn't listed."""

        existing_children = list(self.listbox.get_children())
        for child in existing_children:
            self.listbox.remove(child)

        self._rows_by_id.clear()
        for item in items:
            row = self._create_sidebar_item_row(item)
            self.listbox.add(row)
            self._rows_by_id[item.id] = row

        if not items and self._empty_placeholder_builder:
            placeholder_row = self._create_placeholder_row()
            self.listbox.add(placeholder_row)

        self.listbox.show_all()

        if active_item_id in self._rows_by_id:
            self.select_item(active_item_id)
        elif items:
            self.select_item(items[0].id)

    def select_item(self, item_id: str | None) -> None:
        """Select a sidebar item by its identifier."""

        if item_id is None:
            self.listbox.unselect_all()
            return

        row = self._rows_by_id.get(item_id)
        if row:
            self.listbox.select_row(row)

    def set_empty_placeholder_builder(self, builder: Callable[[], Gtk.Widget] | None) -> None:
        """Set a factory for the widget shown when no sidebar items exist."""

        self._empty_placeholder_builder = builder

    def _create_footer_actions(self, actions: list[tuple[str, str, Callable[[Gtk.Widget], None]]]) -> Gtk.ListBox:
        """Create footer action rows (full-width clickable items with icon and label)."""
        footer_listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        footer_listbox.set_activate_on_single_click(True)
        footer_listbox.set_margin_top(6)
        footer_listbox.set_margin_bottom(6)

        for label, icon_name, callback in actions:
            footer_listbox.add(self._create_action_row(label, icon_name, callback))

        footer_listbox.connect("row-activated", self._on_footer_action_activated)
        footer_listbox.show_all()

        return footer_listbox

    def _create_action_row(self, label: str, icon_name: str, callback: Callable[[Gtk.Widget], None]) -> FooterActionRow:
        """Create a single footer action row."""
        row = FooterActionRow(callback)
        row.set_selectable(False)
        row.set_can_focus(True)
        row.set_activatable(True)
        row.set_tooltip_text(label)

        action_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        action_box.set_margin_top(2)
        action_box.set_margin_bottom(2)
        action_box.set_margin_start(8)
        action_box.set_margin_end(8)

        icon = Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU)
        icon.set_pixel_size(18)
        action_box.pack_start(icon, False, False, 0)

        label_widget = styled(
            Gtk.Label(label=label, halign=Gtk.Align.START),
            "sidebar-item-name",
        )
        action_box.pack_start(label_widget, True, True, 0)

        row.add(action_box)
        row.set_margin_bottom(2)
        row.set_margin_top(2)
        return row

    def _on_footer_action_activated(self, _listbox: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        """Handle footer action activation."""
        if isinstance(row, FooterActionRow):
            row.callback(row)

    def _create_sidebar_item_row(self, item: SidebarItem) -> SidebarItemRow:
        row = SidebarItemRow(item)
        content = self._build_sidebar_item_content(item)
        row.add(content)
        return row

    def _build_sidebar_item_content(self, item: SidebarItem) -> Gtk.Widget:
        content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, margin=8)
        item.icon.set_valign(Gtk.Align.CENTER)
        item.icon.set_halign(Gtk.Align.CENTER)
        content.pack_start(item.icon, False, False, 0)

        text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        text_box.set_hexpand(True)
        name_label = Gtk.Label(
            label=item.name,
            halign=Gtk.Align.START,
            ellipsize=Pango.EllipsizeMode.END,
        )
        styled(name_label, "sidebar-item-name")
        text_box.pack_start(name_label, False, False, 0)

        if item.description:
            description_label = Gtk.Label(
                label=item.description,
                halign=Gtk.Align.START,
                ellipsize=Pango.EllipsizeMode.END,
            )
            styled(description_label, "dim-label", "sidebar-item-description")
            text_box.pack_start(description_label, False, False, 0)
            text_box.set_valign(Gtk.Align.START)
            name_label.set_valign(Gtk.Align.START)
        else:
            text_box.set_valign(Gtk.Align.CENTER)
            name_label.set_valign(Gtk.Align.CENTER)

        content.pack_start(text_box, True, True, 0)

        if item.status:
            label_widget = Gtk.Label(label=item.status)
            label_widget.set_halign(Gtk.Align.CENTER)
            label_widget.set_valign(Gtk.Align.CENTER)
            styled(label_widget, "status-badge", item.status)
            content.pack_start(label_widget, False, False, 0)

        return content

    def _create_placeholder_row(self) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row.set_selectable(False)
        row.set_can_focus(False)
        row.set_activatable(False)
        widget = self._empty_placeholder_builder() if self._empty_placeholder_builder else Gtk.Box()
        row.add(widget)
        return row

    def _on_sidebar_item_selected(self, _listbox: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if isinstance(row, SidebarItemRow):
            row.item.on_activate(row.item)

    def clear_content(self) -> None:
        """Clear the content view."""
        for child in self.content_view.get_children():
            self.content_view.remove(child)

    def set_content(self, widget: Gtk.Widget) -> None:
        """Set the content view to display a widget.

        Args:
            widget: Widget to display in the content area
        """
        self.clear_content()
        self.content_view.pack_start(widget, True, True, 0)
        self.content_view.show_all()
