from __future__ import annotations

import logging
import os
import re
from os.path import dirname, expanduser, expandvars, join
from pathlib import Path
from typing import Callable

from ulauncher.internals import effects
from ulauncher.internals.query import Query
from ulauncher.internals.result import Result
from ulauncher.modes.file_browser.results import FileResult
from ulauncher.modes.mode import Mode
from ulauncher.utils.eventbus import EventBus
from ulauncher.utils.fold_user_path import fold_user_path

_events = EventBus()
logger = logging.getLogger(__name__)

# A variable at the end of a query could still grow into another name ($HOME -> $HOME2)
_UNTERMINATED_VAR_RE = re.compile(r"\$\w+$")


class FileBrowserMode(Mode):
    LIMIT = 50
    THRESHOLD = 40

    def matches_query_str(self, query_str: str) -> bool:
        """
        Enabled for queries like:
        ~/Downloads
        $HOME/Downloads
        /usr/bin/foo
        """
        return f"{query_str.lstrip()} "[0] in ("~", "/", "$")

    def list_files(self, path_str: str, sort_by_atime: bool = False) -> list[str]:
        _paths: dict[os.DirEntry[str], float | str] = {}  # temporary dict for direntry and sort key
        for path in os.scandir(path_str):
            try:
                _paths[path] = path.stat().st_atime if sort_by_atime else path.name.lower()
            except OSError:  # ignore broken symlinks etc
                continue

        def is_dir(entry: os.DirEntry[str]) -> bool:
            # A symlink loop makes is_dir() raise, which the loop above cannot catch
            try:
                return entry.is_dir()
            except OSError:
                return False

        paths = sorted(
            _paths.keys(),
            reverse=sort_by_atime,
            key=lambda p: (is_dir(p), _paths[p]),
        )
        return [p.name for p in paths]

    def filter_by_hidden(self, file_list: list[str], hidden: bool) -> list[str]:
        return [f for f in file_list if f.startswith(".") == hidden]

    def handle_query(self, query: Query, callback: Callable[[effects.EffectMessage], None]) -> None:
        results: list[Result] = []
        try:
            raw_path_str = (query.argument or "").strip()
            if not raw_path_str:
                callback(effects.render_results([]))
                return

            path_str = expanduser(expandvars(raw_path_str))
            folded_path = fold_user_path(path_str)

            # fold normalized paths into the ~ short form with variables removed
            if path_str != folded_path != raw_path_str and not _UNTERMINATED_VAR_RE.search(raw_path_str):
                callback(effects.set_query(str(Query(query.keyword, folded_path))))
                return

            path = Path(path_str)
            closest = next(p for p in (path, *path.parents) if p.exists())
            closest_parent = str(closest)
            remainder = "/".join(path.parts[len(closest.parts) :])

            if closest_parent != ".":  # valid path
                if not remainder:
                    if not path.is_dir():
                        results.append(FileResult(str(path)))
                    else:
                        file_names = self.list_files(str(path), sort_by_atime=True)
                        # Path drops a trailing "." since it means the same directory
                        file_names = self.filter_by_hidden(file_names, hidden=raw_path_str.endswith("/."))
                        results.extend(FileResult(join(closest_parent, name)) for name in file_names[: self.LIMIT])

                else:
                    path_str = remainder
                    file_names = self.filter_by_hidden(self.list_files(closest_parent), hidden=path_str.startswith("."))

                    from ulauncher.utils.fuzzy_search import get_score

                    matches: list[tuple[float, str]] = [(self.THRESHOLD, "")] * self.LIMIT
                    for name in file_names:
                        min_score = matches[-1][0]
                        score = get_score(path_str, name, min_score)
                        if score > min_score:
                            matches[-1] = (score, name)
                            matches.sort(key=lambda match: match[0], reverse=True)

                    results.extend(FileResult(join(closest_parent, name)) for _, name in matches if name)

        except (RuntimeError, OSError):
            results = []

        callback(effects.render_results(results))

    def handle_backspace(self, query_str: str) -> Query | None:
        if "/" in query_str and len(query_str.strip().rstrip("/")) > 1:
            parent = Path(query_str).parent
            # "~root/" and "$VAR/" have no parent, which pathlib represents as "."
            return Query(None, "" if parent == Path() else join(parent, ""))
        return None

    def activate_result(
        self,
        action_id: str,
        result: Result,
        _query: Query,
        callback: Callable[[effects.EffectMessage], None],
    ) -> None:
        if action_id == "go_to":
            callback(effects.set_query(join(fold_user_path(result.path), "")))
        elif action_id == "open_with":
            from ulauncher.modes.file_browser.open_with import get_open_with_results

            callback(effects.render_results(get_open_with_results(result.path)))
        elif action_id == "open_with_app":
            from ulauncher.modes.file_browser.open_with import open_path_with_app

            if open_path_with_app(result.app_id, result.path):
                callback(effects.close_window())
            else:
                callback(effects.do_nothing())
        elif action_id == "open":
            callback(effects.open(result.path))
        elif action_id == "open_parent":
            callback(effects.open(dirname(result.path)))
        elif action_id == "copy_path":
            _events.emit("app:copy_and_close", result.path)
            callback(effects.close_window())
        else:
            logger.error("Unexpected action '%s' for File Browser mode result '%s'", action_id, result)
            callback(effects.do_nothing())
