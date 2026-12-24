import re
from unittest.mock import MagicMock

import pytest
from pytest_mock import MockerFixture

from ulauncher.internals.query import Query
from ulauncher.internals.result import Result
from ulauncher.ui.result_widget import ResultWidget

JUMP_KEYS = ["1", "2", "3", "4", "5"]


def make_row(result: Result, query: Query) -> ResultWidget:
    row = ResultWidget(lambda *_: None, lambda *_: None, JUMP_KEYS, 1.0)
    row.set_result(result, 0, query)
    return row


class TestResultWidget:
    @pytest.fixture(autouse=True)
    def scroll_to_focus(self, mocker: MockerFixture) -> MagicMock:
        return mocker.patch("ulauncher.ui.result_widget.ResultWidget.scroll_to_focus")

    @pytest.mark.parametrize(
        ("result", "is_visible"),
        [
            (Result(), False),
            (Result(description="descr"), True),
            (Result(description="descr", compact=True), False),
        ],
    )
    def test_descr(self, result: Result, is_visible: bool) -> None:
        widget = make_row(result, Query("", None))
        assert widget.descr_label.get_visible() is is_visible

    def test_select(self) -> None:
        result_wgt = make_row(Result(), Query("query", None))
        style = result_wgt.item_box.get_style_context()
        assert "selected" not in style.list_classes()
        result_wgt.select()
        assert "selected" in style.list_classes()
        result_wgt.deselect()
        assert "selected" not in style.list_classes()

    def test_shortcut(self) -> None:
        result_wgt = make_row(Result(), Query("query", None))
        assert result_wgt.shortcut_label.get_text() == "Alt+1"
        result_wgt.set_index(2)
        assert result_wgt.shortcut_label.get_text() == "Alt+3"

    def test_wrap__name_and_description_labels_wrap_instead_of_ellipsizing(self) -> None:
        from gi.repository import Pango

        res = Result(name="long name", description="long descr", wrap=True)
        widget = make_row(res, Query("", None))
        for label in (widget.name_label, widget.descr_label):
            assert label.get_line_wrap()
            assert label.get_ellipsize() == Pango.EllipsizeMode.NONE

    def test_wrap__defaults_to_single_ellipsized_line(self) -> None:
        from gi.repository import Pango

        res = Result(name="long name", description="long descr")
        widget = make_row(res, Query("", None))
        for label in (widget.name_label, widget.descr_label):
            assert not label.get_line_wrap()
            assert label.get_ellipsize() == Pango.EllipsizeMode.MIDDLE

    def test_wrap__highlighting_is_skipped(self) -> None:
        res = Result(name="wrapped name", wrap=True, highlightable=True)
        widget = make_row(res, Query("wrap", None))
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
        widget = make_row(Result(name=name, highlightable=True), Query(None, query))
        assert widget.name_label.get_text() == name
        assert re.sub(r"<span [^>]*>", "<span>", widget.name_label.get_label()) == markup

    def test_set_result__leaves_nothing_from_the_previous_result(self) -> None:
        old = Result(name="old", description="old descr", highlightable=True)
        widget = make_row(old, Query(None, "old"))
        widget.set_result(Result(name="new", compact=True, wrap=True), len(JUMP_KEYS), Query(None, "new"))
        assert widget.name_label.get_label() == "new"
        assert widget.name_label.get_line_wrap()
        assert not widget.descr_label.get_visible()
        assert not widget.shortcut_label.get_text()
