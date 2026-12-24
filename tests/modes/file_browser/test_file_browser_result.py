import os

from ulauncher.modes.file_browser.results import FileResult


class TestFileBrowserResult:
    def test_get_name(self) -> None:
        assert FileResult("/fake/dir").name == "dir"

    def test_name_with_invalid_utf8__is_displayable_and_keeps_path(self) -> None:
        path = os.fsdecode(b"/fake/menu\xe9.txt")
        result = FileResult(path)
        assert result.name == "menu\ufffd.txt"
        assert result.path == path

    def test_icon(self) -> None:
        assert isinstance(FileResult("/fake/").icon, str)
