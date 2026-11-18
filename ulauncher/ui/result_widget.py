from __future__ import annotations

import logging
from typing import Callable

from gi.repository import Gdk, Gtk, Pango

from ulauncher.internals.query import Query
from ulauncher.internals.result import Result
from ulauncher.ui.helpers.monitor import get_text_scaling_factor
from ulauncher.ui.helpers.text_highlighter import highlight_text
from ulauncher.ui.load_icon_surface import load_icon_surface

ELLIPSIZE_MIN_LENGTH = 6
ELLIPSIZE_FORCE_AT_LENGTH = 20
logger = logging.getLogger(__name__)


class ResultWidget(Gtk.EventBox):
    index: int = 0
    name: str
    query: Query
    result: Result
    jump_keys: list[str]
    item_box: Gtk.EventBox
    shortcut_label: Gtk.Label
    title_box: Gtk.Box
    text_container: Gtk.Box
    _scroll_on_allocate: int | None = None

    def __init__(
        self,
        result: Result,
        index: int,
        query: Query,
        on_select: Callable[[int], None],
        on_activate: Callable[[int, bool], None],
        jump_keys: list[str],
    ) -> None:
        self.result = result
        self.query = query
        self._on_select = on_select
        self._on_activate = on_activate
        self.jump_keys = jump_keys
        text_scaling_factor = get_text_scaling_factor()
        icon_size = 25 if result.compact else 40
        icon_box = 25 if result.compact else 50
        inner_margin_x = int(5.0 * text_scaling_factor)
        outer_margin_x = int((23.0 if result.compact else 20.0) * text_scaling_factor)
        margin_y = (2 if result.compact else 3) * text_scaling_factor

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
        icon.set_from_surface(load_icon_surface(result.icon or "gtk-missing-image", icon_size, self.get_scale_factor()))
        icon.set_size_request(icon_box, icon_box)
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

        self.title_box = Gtk.Box()
        self.title_box.get_style_context().add_class("item-name")
        self.title_box.get_style_context().add_class("item-text")

        # title_box should fill vertical space if there's no description
        should_expand = not result.compact and not result.description

        self.text_container.pack_start(self.title_box, should_expand, True, 0)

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
        self.highlight_name()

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
        self.scroll_to_focus()

    def deselect(self) -> None:
        self.item_box.get_style_context().remove_class("selected")

    def scroll_to_focus(self) -> None:
        viewport = self.get_ancestor(Gtk.Viewport)
        if not viewport or not isinstance(viewport, Gtk.Viewport):
            return
        allocation = self.get_allocation()
        if allocation.y < 0:
            # A row built since the last layout has GTK's placeholder allocation, so scroll once it is laid out
            if self._scroll_on_allocate is None:
                self._scroll_on_allocate = self.connect("size-allocate", self._scroll_after_allocate)
            return
        viewport_height = viewport.get_allocation().height
        adjustment = viewport.get_vadjustment()
        scroll_y = adjustment.get_value()
        bottom = allocation.y + allocation.height
        if scroll_y > allocation.y:  # Scroll up if the widget is above visible area
            adjustment.set_value(allocation.y)
        elif viewport_height + scroll_y < bottom:  # Scroll down if the widget is below visible area
            adjustment.set_value(bottom - viewport_height)

    def _scroll_after_allocate(self, *_args: object) -> None:
        if self._scroll_on_allocate is not None:
            self.disconnect(self._scroll_on_allocate)
            self._scroll_on_allocate = None
        if self.item_box.get_style_context().has_class("selected"):
            self.scroll_to_focus()

    def highlight_name(self) -> None:
        if self.result.wrap:
            # highlighting splits the name into labels that cannot reflow as one paragraph
            labels = [self._make_text_label(self.result.name)]
        elif (highlightable_input := self.result.get_highlightable_input(str(self.query))) and (
            self.result.searchable or self.result.highlightable
        ):
            labels = []
            for label_text, is_highlight in highlight_text(highlightable_input, self.result.name):
                ellipsize_min = ELLIPSIZE_MIN_LENGTH if not is_highlight else ELLIPSIZE_FORCE_AT_LENGTH
                ellipsize = Pango.EllipsizeMode.MIDDLE if len(label_text) > ellipsize_min else Pango.EllipsizeMode.NONE
                label = Gtk.Label(label=label_text, ellipsize=ellipsize)
                if is_highlight:
                    label.get_style_context().add_class("item-highlight")
                labels.append(label)
        else:
            labels = [Gtk.Label(label=self.result.name, ellipsize=Pango.EllipsizeMode.MIDDLE)]

        # a wrapped label must fill the row so it has a width to reflow against
        expand = self.result.wrap
        for label in labels:
            self.title_box.pack_start(label, expand, expand, 0)

    def on_click(self, _widget: Gtk.Widget, event: Gdk.EventButton | None = None) -> None:
        alt = bool(event and event.button != 1)  # right click
        self._on_activate(self.index, alt)

    def on_mouse_hover(self, _widget: Gtk.Widget, event: Gdk.EventCrossing) -> None:
        # event.time is 0 it means the mouse didn't move, but the window scrolled behind the mouse
        if event.time:
            self._on_select(self.index)
