import os
from pathlib import Path

from ulauncher import paths
from ulauncher.modes.extensions import extension_finder


def test_find_extensions__test_extension__is_found() -> None:
    ext_path = os.path.dirname(os.path.abspath(__file__))
    (ext_id, path) = next(iter(extension_finder.iterate([ext_path])))
    assert ext_id == "test_extension"
    assert path == f"{ext_path}/test_extension"


def test_is_manageable__symlinked_data_dir(tmp_path: Path) -> None:
    ext_path = tmp_path / "real" / "ext"
    ext_path.mkdir(parents=True)
    (ext_path / "manifest.json").touch()
    (ext_path / "main.py").touch()
    (tmp_path / "link").symlink_to(tmp_path / "real")

    assert extension_finder.is_manageable(str(tmp_path / "link" / "ext"), str(tmp_path / "link"))


def test_scratch_dirs__are_outside_every_scanned_dir() -> None:
    for scratch_dir in (*paths.STAGING_ROOTS, paths.REPO_CACHE):
        for scanned_dir in paths.ALL_EXTENSIONS_DIRS:
            assert not scratch_dir.startswith(f"{scanned_dir}{os.sep}")
        assert not scratch_dir.startswith(f"{paths.INSTALLED_THEMES}{os.sep}")
