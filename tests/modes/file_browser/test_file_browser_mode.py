from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pytest_mock import MockerFixture

from ulauncher.internals import effects
from ulauncher.internals.effects import EffectMessage, EffectType
from ulauncher.internals.query import Query
from ulauncher.internals.result import Result
from ulauncher.modes.file_browser.file_browser_mode import FileBrowserMode


def get_results(mode: FileBrowserMode, query: Query) -> list[Result]:
    """Helper to collect results from callback-based handle_query."""
    results: list[Result] = []

    def collect(msg: object) -> None:
        if isinstance(msg, dict) and msg["type"] == EffectType.RENDER_RESULTS:
            results.extend(msg["results"])

    mode.handle_query(query, collect)
    return results


def get_effects(mode: FileBrowserMode, query: Query) -> list[EffectMessage]:
    """Helper to collect all effect messages from callback-based handle_query."""
    effects_sent: list[EffectMessage] = []
    mode.handle_query(query, effects_sent.append)
    return effects_sent


class MockDirEntry:
    def __init__(self, name: str, atime: int, is_file: bool = True) -> None:
        self.name = name
        self._atime = atime
        self._is_file = is_file

    def is_dir(self) -> bool:
        return not self._is_file

    def is_file(self) -> bool:
        return self._is_file

    def stat(self) -> SimpleNamespace:
        return SimpleNamespace(st_atime=self._atime)


class TestFileBrowserMode:
    @pytest.fixture(autouse=True)
    def scandir(self, mocker: MockerFixture) -> MagicMock:
        sd = mocker.patch("ulauncher.modes.file_browser.file_browser_mode.os.scandir")
        sd.return_value = [
            MockDirEntry("a", 1655837759),
            MockDirEntry("D", 1655839002),
            MockDirEntry("B", 1655839892),
            MockDirEntry("c", 1655837959),
        ]
        return sd

    @pytest.fixture
    def mode(self) -> FileBrowserMode:
        return FileBrowserMode()

    def test_is_enabled(self, mode: FileBrowserMode) -> None:
        assert mode.matches_query_str("~/Downloads")
        assert mode.matches_query_str("~")
        assert mode.matches_query_str("$HOME/Videos")
        assert mode.matches_query_str("/usr/bin")
        assert mode.matches_query_str("/")
        assert mode.matches_query_str(" /foo/bar")

        assert not mode.matches_query_str("test")
        assert not mode.matches_query_str("+")
        assert not mode.matches_query_str(" ")

    def test_list_files(self, mode: FileBrowserMode) -> None:
        assert mode.list_files("path") == ["a", "B", "c", "D"]
        assert mode.list_files("path", sort_by_atime=True) == ["B", "D", "c", "a"]

    def test_handle_query__path_from_q_exists__dir_listing_rendered(self) -> None:
        query = Query(None, "/tmp/")
        flattened_results = [str(r.path) for r in get_results(FileBrowserMode(), query)]
        assert flattened_results == ["/tmp/B", "/tmp/D", "/tmp/c", "/tmp/a"]

    @pytest.mark.parametrize(
        ("query_arg", "names"), [("/tmp/", ["b"]), ("/tmp/b", ["b"]), ("/tmp/.", [".b"]), ("/tmp/.b", [".b"])]
    )
    def test_handle_query__leading_dot__decides_if_only_hidden_files_match(
        self, mode: FileBrowserMode, scandir: MagicMock, query_arg: str, names: list[str]
    ) -> None:
        scandir.return_value = [MockDirEntry(".b", 1), MockDirEntry("b", 2)]
        assert [r.name for r in get_results(mode, Query(None, query_arg))] == names

    def test_handle_query__existing_file_path__returns_file(self, mode: FileBrowserMode, tmp_path: Path) -> None:
        # Not __file__: the fixture path lives under $HOME, which handle_query rewrites to ~
        file_path = tmp_path / "file.txt"
        file_path.write_text("x")
        results = get_results(mode, Query(None, str(file_path)))
        assert [str(r.path) for r in results] == [str(file_path)]

    def test_handle_query__invalid_path__empty_list_rendered(self, mode: FileBrowserMode) -> None:
        query = Query(None, "~~")
        assert get_results(mode, query) == []

    @pytest.mark.parametrize(
        ("query_arg", "rewritten"),
        [
            ("$HOME/", "~/"),
            ("$HOME/Downloads", "~/Downloads"),
            ("$HOME/Downloads/", "~/Downloads/"),
            (f"{Path.home()}/", "~/"),
            (f"{Path.home()}/Downloads", "~/Downloads"),
        ],
    )
    def test_handle_query__terminated_home_path__rewritten_to_tilde(
        self, mode: FileBrowserMode, query_arg: str, rewritten: str
    ) -> None:
        assert get_effects(mode, Query(None, query_arg)) == [effects.set_query(rewritten)]

    @pytest.mark.parametrize(
        ("query_str", "expected"),
        [
            ("/usr/bin", "/usr/"),
            ("/usr/", "/"),
            ("~/Music/", "~/"),
            ("~root/x/", "~root/"),
            ("~root/", ""),
            ("$XDG_RUNTIME_DIR/", ""),
            ("/", None),
            ("~/", None),
        ],
    )
    def test_handle_backspace(self, mode: FileBrowserMode, query_str: str, expected: str | None) -> None:
        query = mode.handle_backspace(query_str)
        assert (None if query is None else str(query)) == expected

    @pytest.mark.parametrize("query_arg", ["$HOME", "$USER/"])
    def test_handle_query__unfinished_variable_query__listed_without_rewrite(
        self, mode: FileBrowserMode, query_arg: str
    ) -> None:
        assert [msg["type"] for msg in get_effects(mode, Query(None, query_arg))] == [EffectType.RENDER_RESULTS]


# Outside the class, which patches os.scandir. "b_dir" sorts between the other two names, so
# treating the loop as a directory would give a different order.
def test_list_files__symlink_loop__sorts_as_a_file(tmp_path: Path) -> None:
    (tmp_path / "a_file").touch()
    (tmp_path / "b_dir").mkdir()
    (tmp_path / "loop").symlink_to(tmp_path / "loop")

    assert FileBrowserMode().list_files(str(tmp_path)) == ["a_file", "loop", "b_dir"]
