from __future__ import annotations

import logging
from math import inf
from typing import TYPE_CHECKING, Callable, Sequence, cast

from gi.repository import Gdk, Gtk

from ulauncher.internals.query import Query
from ulauncher.utils import scheduling

if TYPE_CHECKING:
    from ulauncher.internals.result import Result
    from ulauncher.internals.results_update import ResultsUpdate
    from ulauncher.ui.result_widget import ResultWidget
    from ulauncher.utils.settings import Settings

logger = logging.getLogger(__name__)


class ResultsView(Gtk.ScrolledWindow):
    """Scrollable list of results, owning the result widgets and the selection within them."""

    _has_wrapped_results = False
    _index = 0
    _user_selected = False  # True once the user actively moved the selection (keyboard/mouse)
    _query = Query(None, "")
    _pointer_pos: tuple[float, float] | None = None

    def __init__(
        self,
        settings: Settings,
        apply_css: Callable[[Gtk.Widget], None],
        activate_result: Callable[[bool], None],
    ) -> None:
        super().__init__(
            can_focus=False,
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            propagate_natural_height=True,
            shadow_type=Gtk.ShadowType.IN,
        )
        self._settings = settings
        self._apply_css = apply_css
        self._activate_result = activate_result
        self._widgets: list[ResultWidget] = []
        self._unbuilt: list[Result] = []
        self._box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._box.get_style_context().add_class("result-box")
        self._box.connect("size-allocate", self._fit_results_height)
        self.add(self._box)
        # GTK only detaches the box from its implicit viewport, which would keep the rows and the window alive
        self.connect("destroy", lambda *_: self._box.destroy())
        self.get_vadjustment().connect("value-changed", self._on_scroll)
        self.connect("unmap", self._forget_pointer_pos)

    @property
    def has_results(self) -> bool:
        return bool(self._widgets)

    def set_max_height(self, height: int) -> None:
        self.set_property("max-content-height", height)
        # The rows built so far may not fill the new height
        self._build_rows(inf)

    def render(self, update: ResultsUpdate) -> None:
        # A new query resets navigation; streamed batches of the same query keep the user's pick.
        if str(update["query"]) != str(self._query):
            self._user_selected = False
        self._query = update["query"]

        if update["append"] and self._widgets:
            self._append_results(update)
        else:
            self._replace_results(update)

    def get_active_result(self) -> Result | None:
        selected = self._selected
        return selected.result if selected else None

    def select(self, index: int) -> None:
        if index >= len(self._widgets):
            self._build_remaining_rows()
        self._select(index)
        self._user_selected = True

    def go_up(self) -> None:
        self.select((self._index or len(self._widgets) + len(self._unbuilt)) - 1)

    def go_down(self) -> None:
        next_index = self._index + 1
        self.select(next_index if next_index < len(self._widgets) + len(self._unbuilt) else 0)

    def _replace_results(self, update: ResultsUpdate) -> None:
        previous_pick = self.get_active_result() if self._user_selected else None
        if self._selected:
            self._selected.deselect()
        old_rows = self._widgets
        self._widgets = []
        self._index = 0
        self._unbuilt = []
        self.get_vadjustment().set_value(0)

        result_list = update["results"][: self._limit()]
        had_wrapped_results = self._has_wrapped_results
        # stock sizing works for single-line results; only wrapped ones need _fit_results_height
        self._has_wrapped_results = any(result.wrap for result in result_list)
        if not self._has_wrapped_results:
            self.set_min_content_height(-1)  # restore stock sizing

        if not result_list:
            # Hide the scroll container when there are no results since it normally takes up a
            # minimum amount of space even if it is empty.
            self._user_selected = False
            self._box.foreach(lambda w: w.destroy())
            self.hide()
            logger.debug("Hiding results container, no results found")
            return

        logger.debug("Render %s results", len(result_list))
        self._box.set_margin_bottom(10)
        self._box.set_margin_top(3)
        self._unbuilt = result_list
        max_height = self.get_property("max-content-height")
        # GTK keeps the height of a visible row when its text starts or stops wrapping
        can_reuse_rows = not had_wrapped_results and not self._has_wrapped_results
        self._build_rows(max_height if max_height > 0 else inf, old_rows if can_reuse_rows else ())
        for row in old_rows:
            if row not in self._widgets:
                row.destroy()
        preselectable_names = [update["selected_name"], previous_pick and previous_pick.name]
        if any(result.name in preselectable_names for result in self._unbuilt):
            self._build_rows(inf)
        self._apply_selection(update["selected_name"], previous_pick)
        self.show_all()

    def _append_results(self, update: ResultsUpdate) -> None:
        self._build_remaining_rows()
        new_results = update["results"][: max(0, self._limit() - len(self._widgets))]
        if not new_results:
            return
        if any(result.wrap for result in new_results):
            self._has_wrapped_results = True
        self._unbuilt = new_results
        self._build_rows(inf)
        # keep the user's pick; only (re)evaluate the default when they haven't navigated
        if not self._user_selected:
            self._apply_selection(update["selected_name"], None)
        self.show_all()

    def _build_rows(self, min_height: float, reusable_rows: Sequence[ResultWidget] = ()) -> None:
        """Build rows for the unbuilt results until the new rows are sure to reach min_height."""
        from ulauncher.ui.helpers.monitor import get_text_scaling_factor
        from ulauncher.ui.result_widget import ResultWidget, get_row_size

        jump_keys = self._settings.get_jump_keys()
        text_scaling_factor = get_text_scaling_factor()
        height = 0
        while self._unbuilt and height < min_height:
            result = self._unbuilt.pop(0)
            index = len(self._widgets)
            if index < len(reusable_rows):
                widget = reusable_rows[index]
            else:
                widget = ResultWidget(self._select_and_activate, jump_keys, text_scaling_factor)
                widget.connect("motion-notify-event", self._on_pointer_motion)
                self._box.add(widget)
                self._apply_css(widget)
            widget.set_result(result, index, self._query)
            widget.show_all()
            self._widgets.append(widget)
            height += get_row_size(result).icon_box

    def _build_remaining_rows(self) -> None:
        if self._unbuilt:
            self._build_rows(inf)
            # Lay out the new rows now, so that selecting one can scroll to it
            cast("Gtk.Container", self.get_toplevel()).check_resize()

    def _on_scroll(self, adjustment: Gtk.Adjustment) -> None:
        if adjustment.get_value() > 0:
            self._build_rows(inf)

    def _on_pointer_motion(self, row: ResultWidget, event: Gdk.EventMotion) -> None:
        # XWayland sends a motion event when the window maps under a pointer that is standing
        # still, so only a change of position means the user moved the mouse.
        pos = (event.x_root, event.y_root)
        moved = self._pointer_pos is not None and pos != self._pointer_pos
        self._pointer_pos = pos
        if moved and (row.index != self._index or not self._user_selected):
            self.select(row.index)

    def _forget_pointer_pos(self, _widget: Gtk.Widget) -> None:
        self._pointer_pos = None

    def _select_and_activate(self, index: int, alt: bool) -> None:
        self.select(index)
        self._activate_result(alt)

    def _apply_selection(self, selected_name: str | None, previous_pick: Result | None) -> None:
        # Keep the user's pick across a streaming replace if it is still present.
        if previous_pick:
            for index, widget in enumerate(self._widgets):
                if widget.result.name == previous_pick.name:
                    self.select(index)
                    return
            self._user_selected = False
        self._select(self._index_for_name(selected_name))

    def _select(self, index: int) -> None:
        if not self._widgets:
            return
        if not 0 <= index < len(self._widgets):
            index = 0
        if self._selected:
            self._selected.deselect()
        self._index = index
        self._widgets[index].select()

    @property
    def _selected(self) -> ResultWidget | None:
        if len(self._widgets) > self._index:
            return self._widgets[self._index]
        return None

    def _limit(self) -> int:
        return len(self._settings.get_jump_keys()) or 25

    def _index_for_name(self, name: str | None) -> int:
        """Index of the first searchable result with this name, or 0 if none matches."""
        for index, widget in enumerate(self._widgets):
            if widget.result.searchable and widget.result.name == name:
                return index
        return 0

    def _fit_results_height(self, box: Gtk.Box, allocation: Gdk.Rectangle) -> None:
        """GtkScrolledWindow measures its natural height without height-for-width,
        clipping wrapped (Result.wrap) labels - request the real height instead."""
        if not self._has_wrapped_results or allocation.width <= 0:
            return  # nothing to fit, or an early allocation pass with no usable width yet
        current_height = self.get_min_content_height()
        max_height = self.get_property("max-content-height")
        needed_height = box.get_preferred_height_for_width(allocation.width)[1]
        if max_height > 0:
            needed_height = min(needed_height, max_height)
        if abs(needed_height - current_height) > 1:  # tolerance: a scrollbar can shift the width by ~1px
            self.set_min_content_height(needed_height)
            # the in-progress allocation pass ignores the new request
            scheduling.run_when_idle(self.queue_resize)
