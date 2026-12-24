from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Iterator

from ulauncher import paths
from ulauncher.utils import scheduling
from ulauncher.utils.lru_cache import lru_cache

if TYPE_CHECKING:
    from cairo import ImageSurface


logger = logging.getLogger(__name__)

DEFAULT_EXE_ICON = f"{paths.ASSETS}/icons/executable.png"


@lru_cache(maxsize=512)
def load_icon_surface(icon: str, size: int, scaling_factor: int = 1) -> ImageSurface:
    from gi.repository import Gdk, GdkPixbuf

    from ulauncher.gi import GLib

    real_size = size * scaling_factor
    try:
        if not icon.startswith("/"):
            from ulauncher.ui.get_icon_path import get_icon_path

            icon = get_icon_path(icon, real_size) or DEFAULT_EXE_ICON
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(icon, real_size, real_size)
        if not pixbuf:
            msg = f"Could not load icon pixbuf: {icon}"
            raise RuntimeError(msg)
        return Gdk.cairo_surface_create_from_pixbuf(pixbuf, scaling_factor)
    except GLib.Error as e:
        if icon == DEFAULT_EXE_ICON:
            msg = f"Could not load fallback icon: {icon}"
            raise RuntimeError(msg) from e

        logger.warning("Could not load specified icon %s (%s). Will use fallback icon", icon, e)
        return load_icon_surface(DEFAULT_EXE_ICON, size, scaling_factor)


def preload_icon_surfaces(icons: Iterator[str], size: int, scaling_factor: int) -> None:
    """Load the icons into the cache, one per idle callback to not block the main loop for long."""
    if icon := next(icons, None):
        load_icon_surface(icon, size, scaling_factor)
        scheduling.run_when_idle(preload_icon_surfaces, icons, size, scaling_factor)
