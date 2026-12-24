from __future__ import annotations

import logging
from itertools import islice
from typing import Callable, Iterator

from ulauncher import app_id
from ulauncher.gi import Gio, GioUnix
from ulauncher.internals import effects
from ulauncher.internals.query import Query
from ulauncher.internals.result import Result
from ulauncher.modes.apps.app_rankings import AppRankings
from ulauncher.modes.apps.app_result import ACTION_PREFIX, AppResult
from ulauncher.modes.apps.launch_app import launch_app
from ulauncher.modes.mode import Mode
from ulauncher.utils.settings import Settings

logger = logging.getLogger(__name__)


class AppMode(Mode):
    def __init__(self) -> None:
        self._apps: list[GioUnix.DesktopAppInfo] = []
        # Keep a reference, or the monitor is freed
        self._app_monitor = Gio.AppInfoMonitor.get()
        self._app_monitor.connect("changed", lambda *_: self._apps.clear())

    def handle_query(self, _query: Query, callback: Callable[[effects.EffectMessage], None]) -> None:
        # App mode contributes search triggers but does not handle direct query-mode execution.
        callback(effects.render_results([]))

    def get_triggers(self) -> Iterator[AppResult]:
        settings = Settings.load()

        if not settings.enable_application_mode:
            return

        if not self._apps:
            self._apps = GioUnix.DesktopAppInfo.get_all()
        for app in self._apps:
            executable = app.get_executable()
            if not executable or not app.get_display_name():
                continue
            if not app.get_show_in() and not settings.disable_desktop_filters:
                continue
            # Make an exception for gnome-control-center, because all the very useful specific settings
            # like "Keyboard", "Wi-Fi", "Sound" etc have NoDisplay=true
            if app.get_nodisplay() and executable != "gnome-control-center":
                continue
            # Don't show Ulauncher app in own list
            if app.get_id() == f"{app_id}.desktop":
                continue

            yield AppResult(app)

    def get_home_results(self, limit: int) -> list[AppResult]:
        """Get the top {N} apps (by recency-weighted score) to show when the query is empty"""
        if not Settings.load().enable_application_mode:
            return []
        return list(islice(filter(None, map(AppResult.from_id, AppRankings.load().get_app_ids())), limit))

    def activate_result(
        self,
        action_id: str,
        result: Result,
        _query: Query,
        callback: Callable[[effects.EffectMessage], None],
    ) -> None:
        if action_id == "launch" or action_id.startswith(ACTION_PREFIX):
            if not isinstance(result, AppResult):
                logger.error("Expected AppResult but got %s", type(result).__name__)
                callback(effects.do_nothing())
                return
            AppRankings.load().bump(result.app_id)
            if action_id == "launch":
                if not launch_app(result.app_id):
                    logger.error("Could not launch app %s", result.app_id)
            elif not launch_app(result.app_id, action_name=action_id[len(ACTION_PREFIX) :]):
                logger.error("Could not run action %s of app %s", action_id, result.app_id)
            callback(effects.close_window())
            return
        logger.error("Unexpected action '%s' for App mode result '%s'", action_id, result)
        callback(effects.do_nothing())
