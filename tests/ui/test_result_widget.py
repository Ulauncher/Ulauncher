import re
from typing import cast
from unittest.mock import MagicMock

import pytest
from pytest_mock import MockerFixture

from ulauncher.internals.query import Query
from ulauncher.internals.result import Result
from ulauncher.ui.result_widget import ResultWidget

JUMP_KEYS = ["1", "2", "3", "4", "5"]


def noop(*_args: object) -> None:
    pass


class TestResultWidget:
    @pytest.fixture(autouse=True)
    def scroll_to_focus(self, mocker: MockerFixture) -> MagicMock:
        return mocker.patch("ulauncher.ui.result_widget.ResultWidget.scroll_to_focus")

    def test_descr(self) -> None:
        assert (
            len(ResultWidget(Result(), 0, Query("", None), noop, noop, JUMP_KEYS, 1.0).text_container.get_children())
            == 1
        )
        res = Result(description="descr")
        assert len(ResultWidget(res, 0, Query("", None), noop, noop, JUMP_KEYS, 1.0).text_container.get_children()) == 2
        res = Result(description="descr", compact=True)
        assert len(ResultWidget(res, 0, Query("", None), noop, noop, JUMP_KEYS, 1.0).text_container.get_children()) == 1

    def test_select(self) -> None:
        result_wgt = ResultWidget(Result(), 0, Query("query", None), noop, noop, JUMP_KEYS, 1.0)
        style = result_wgt.item_box.get_style_context()
        assert "selected" not in style.list_classes()
        result_wgt.select()
        assert "selected" in style.list_classes()
        result_wgt.deselect()
        assert "selected" not in style.list_classes()

    def test_shortcut(self) -> None:
        result_wgt = ResultWidget(Result(), 0, Query("query", None), noop, noop, JUMP_KEYS, 1.0)
        assert result_wgt.shortcut_label.get_text() == "Alt+1"
        result_wgt.set_index(2)
        assert result_wgt.shortcut_label.get_text() == "Alt+3"

    def test_wrap__name_and_description_labels_wrap_instead_of_ellipsizing(self) -> None:
        from gi.repository import Gtk, Pango

        res = Result(name="long name", description="long descr", wrap=True)
        widget = ResultWidget(res, 0, Query("", None), noop, noop, JUMP_KEYS, 1.0)

        descr_label = cast("Gtk.Label", widget.text_container.get_children()[1])
        for label in (widget.name_label, descr_label):
            assert label.get_line_wrap()
            assert label.get_ellipsize() == Pango.EllipsizeMode.NONE

    def test_wrap__defaults_to_single_ellipsized_line(self) -> None:
        from gi.repository import Gtk, Pango

        res = Result(name="long name", description="long descr")
        widget = ResultWidget(res, 0, Query("", None), noop, noop, JUMP_KEYS, 1.0)

        descr_label = cast("Gtk.Label", widget.text_container.get_children()[1])
        for label in (widget.name_label, descr_label):
            assert not label.get_line_wrap()
            assert label.get_ellipsize() == Pango.EllipsizeMode.MIDDLE

    def test_wrap__highlighting_is_skipped(self) -> None:
        res = Result(name="wrapped name", wrap=True, highlightable=True)
        widget = ResultWidget(res, 0, Query("wrap", None), noop, noop, JUMP_KEYS, 1.0)
        widget.highlight_name()
        assert widget.name_label.get_label() == "wrapped name"

    @pytest.mark.parametrize(
        ("name", "query", "markup"),
        [
            ("Tom & <Jerry>", "jerry", "Tom &amp; &lt;<span>Jerry</span>&gt;"),
            ("Date & Time", "&", "Date <span>&amp;</span> Time"),
            ("R&D", "r&d", "<span>R&amp;D</span>"),
            ("a &amp; b", "amp", "a &amp;<span>amp</span>; b"),
        ],
    )
    def test_highlight__marks_the_match_and_keeps_special_characters(self, name: str, query: str, markup: str) -> None:
        res = Result(name=name, highlightable=True)
        widget = ResultWidget(res, 0, Query(None, query), noop, noop, JUMP_KEYS, 1.0)
        widget.highlight_name()
        assert widget.name_label.get_text() == name
        assert re.sub(r"<span [^>]*>", "<span>", widget.name_label.get_label()) == markup
