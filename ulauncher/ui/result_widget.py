from __future__ import annotations

import logging
from typing import Callable, NamedTuple

from gi.repository import Gdk, Gtk, Pango

from ulauncher.gi import GLib
from ulauncher.internals.query import Query
from ulauncher.internals.result import Result
from ulauncher.ui.helpers.text_highlighter import highlight_text
from ulauncher.ui.load_icon_surface import load_icon_surface

logger = logging.getLogger(__name__)


class RowSize(NamedTuple):
    icon: int
    icon_box: int  # the square around the icon, which a row is never lower than
    margin_x: int
    margin_y: int


NORMAL_SIZE = RowSize(icon=40, icon_box=50, margin_x=20, margin_y=3)
COMPACT_SIZE = RowSize(icon=25, icon_box=25, margin_x=23, margin_y=2)


def get_row_size(result: Result) -> RowSize:
    return COMPACT_SIZE if result.compact else NORMAL_SIZE


class ResultWidget(Gtk.EventBox):
    index: int = 0
    name: str
    query: Query
    result: Result
    jump_keys: list[str]
    item_box: Gtk.EventBox
    shortcut_label: Gtk.Label
    name_label: Gtk.Label
    text_container: Gtk.Box

    def __init__(
        self,
        result: Result,
        index: int,
        query: Query,
        on_select: Callable[[int], None],
        on_activate: Callable[[int, bool], None],
        jump_keys: list[str],
        text_scaling_factor: float,
    ) -> None:
        self.result = result
        self.query = query
        self._on_select = on_select
        self._on_activate = on_activate
        self.jump_keys = jump_keys
        size = get_row_size(result)
        inner_margin_x = int(5.0 * text_scaling_factor)
        outer_margin_x = int(size.margin_x * text_scaling_factor)
        margin_y = int(size.margin_y * text_scaling_factor)

        super().__init__()
        self.get_style_context().add_class("item-frame")
        self.connect("button-release-event", self.on_click)
        self.connect("enter_notify_event", self.on_mouse_hover)

        self.item_box = Gtk.EventBox()
        self.item_box.get_style_context().add_class("item-box")
        self.add(self.item_box)
        item_container = Gtk.Box()
        item_container.get_style_context().add_class("item-container")
        self.item_box.add(item_container)

        icon = Gtk.Image()
        icon.set_from_surface(load_icon_surface(result.icon or "gtk-missing-image", size.icon, self.get_scale_factor()))
        icon.set_size_request(size.icon_box, size.icon_box)
        icon.get_style_context().add_class("item-icon")
        item_container.pack_start(icon, False, True, 0)

        self.text_container = Gtk.Box(
            width_request=int(350.0 * text_scaling_factor),
            margin_start=inner_margin_x,
            margin_end=inner_margin_x,
            orientation=Gtk.Orientation.VERTICAL,
            valign=Gtk.Align.CENTER,
        )
        item_container.pack_start(self.text_container, True, True, 0)

        self.shortcut_label = Gtk.Label(justify=Gtk.Justification.RIGHT, width_request=44)
        self.shortcut_label.get_style_context().add_class("item-shortcut")
        self.shortcut_label.get_style_context().add_class("item-text")
        item_container.pack_end(self.shortcut_label, False, True, 0)

        self.set_index(index)

        item_container.get_style_context().add_class("small-result-item")

        title_box = Gtk.Box()
        title_box.get_style_context().add_class("item-name")
        title_box.get_style_context().add_class("item-text")
        self.name_label = self._make_text_label(result.name)
        title_box.pack_start(self.name_label, True, True, 0)

        # title_box should fill vertical space if there's no description
        should_expand = not result.compact and not result.description

        self.text_container.pack_start(title_box, should_expand, True, 0)

        item_container.set_property("margin-start", outer_margin_x)
        item_container.set_property("margin-end", outer_margin_x)
        item_container.set_property("margin-top", margin_y)
        item_container.set_property("margin-bottom", margin_y)

        if result.description and not result.compact:
            descr_label = self._make_text_label()
            descr_label.get_style_context().add_class("item-descr")
            descr_label.get_style_context().add_class("item-text")
            descr_label.set_text(result.description)
            self.text_container.pack_start(descr_label, False, True, 0)

    def _make_text_label(self, text: str = "") -> Gtk.Label:
        if self.result.wrap:
            return Gtk.Label(label=text, hexpand=True, xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
        # max_width_chars=1 lets the label shrink below its natural size so ellipsizing kicks in
        return Gtk.Label(label=text, hexpand=True, max_width_chars=1, xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE)

    def set_index(self, index: int) -> None:
        """
        Set index for the item and assign shortcut
        """
        self.index = index
        if index < len(self.jump_keys):
            self.shortcut_label.set_text(f"Alt+{self.jump_keys[index]}")

    def select(self) -> None:
        self.item_box.get_style_context().add_class("selected")
        self.highlight_name()
        self.scroll_to_focus()

    def deselect(self) -> None:
        self.item_box.get_style_context().remove_class("selected")
        self.highlight_name()

    def scroll_to_focus(self) -> None:
        viewport = self.get_ancestor(Gtk.Viewport)
        if not viewport or not isinstance(viewport, Gtk.Viewport):
            return
        viewport_height = viewport.get_allocation().height
        adjustment = viewport.get_vadjustment()
        scroll_y = adjustment.get_value()
        allocation = self.get_allocation()
        bottom = allocation.y + allocation.height
        if scroll_y > allocation.y:  # Scroll up if the widget is above visible area
            adjustment.set_value(allocation.y)
        elif viewport_height + scroll_y < bottom:  # Scroll down if the widget is below visible area
            adjustment.set_value(bottom - viewport_height)

    def highlight_name(self) -> None:
        """Color the parts matching the query. The theme has to be applied first, since it has the color."""
        name = self.result.name
        highlightable_input = self.result.get_highlightable_input(str(self.query))
        can_highlight = (self.result.searchable or self.result.highlightable) and not self.result.wrap
        if not highlightable_input or not can_highlight:
            self.name_label.set_text(name)
            return

        color = self._get_highlight_color()
        markup = ""
        for text, is_highlight in highlight_text(highlightable_input, name):
            escaped = GLib.markup_escape_text(text)
            markup += f'<span foreground="{color}">{escaped}</span>' if is_highlight else escaped
        self.name_label.set_markup(markup)

    def _get_highlight_color(self) -> str:
        style = self.name_label.get_style_context()
        style.save()
        style.add_class("item-highlight")
        color = style.get_color(style.get_state())
        style.restore()
        return "#" + "".join(f"{round(c * 255):02x}" for c in (color.red, color.green, color.blue, color.alpha))

    def on_click(self, _widget: Gtk.Widget, event: Gdk.EventButton | None = None) -> None:
        alt = bool(event and event.button != 1)  # right click
        self._on_activate(self.index, alt)

    def on_mouse_hover(self, _widget: Gtk.Widget, event: Gdk.EventCrossing) -> None:
        # event.time is 0 it means the mouse didn't move, but the window scrolled behind the mouse
        if event.time:
            self._on_select(self.index)
