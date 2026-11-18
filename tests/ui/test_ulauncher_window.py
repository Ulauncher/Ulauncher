from __future__ import annotations

from typing import Any

import pytest
from pytest_mock import MockerFixture

from ulauncher.internals.query import Query
from ulauncher.internals.result import Result
from ulauncher.internals.results_update import results_update
from ulauncher.ui.ulauncher_window import UlauncherWindow


class FakeApp:
    """Answers every query with one result named after it, and records what runs."""

    def __init__(self) -> None:
        self.query = ""
        self.queries: list[str] = []
        self.window: UlauncherWindow | None = None

    def query_changed(self, query_str: str) -> None:
        self.query = query_str
        self.queries.append(query_str)
        assert self.window
        results = [Result(name=f"result for {query_str}", searchable=True)] if query_str else []
        self.window.show_results(results_update(results, Query(None, query_str)))

    def set_query(self, value: str, update_input: bool = True) -> None:
        self.query = value
        if update_input and self.window:
            self.window.set_input(value)


@pytest.fixture
def window(mocker: MockerFixture) -> Any:
    mocker.patch("ulauncher.ui.result_widget.ResultWidget.scroll_to_focus")
    app = FakeApp()
    mocker.patch.object(UlauncherWindow, "get_app", return_value=app)
    win = UlauncherWindow()
    app.window = win
    yield win
    win.destroy()


def test_focus_out__closes_at_once_when_the_launched_app_takes_focus(window: Any, mocker: MockerFixture) -> None:
    timer = mocker.patch("ulauncher.ui.ulauncher_window.scheduling.timer")
    window.show()
    window.is_ready = True
    window._awaiting_app_focus = True

    window.on_focus_out()

    assert not window.get_visible()
    timer.assert_not_called()


def test_focus_out__waits_before_closing_otherwise(window: Any, mocker: MockerFixture) -> None:
    """The compositor can take focus away for a moment around the hotkey."""
    timer = mocker.patch("ulauncher.ui.ulauncher_window.scheduling.timer")
    window.show()
    window.is_ready = True

    window.on_focus_out()

    assert window.get_visible()
    timer.assert_called_once()
