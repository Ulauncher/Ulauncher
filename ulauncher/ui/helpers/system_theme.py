from __future__ import annotations

from typing import Any, Callable

from ulauncher.gi import Gio


def _get_interface_settings() -> Gio.Settings | None:
    """Return None if there is no color scheme to read. Gio aborts the process for a missing schema or key."""
    source = Gio.SettingsSchemaSource.get_default()
    schema = source.lookup("org.gnome.desktop.interface", True) if source else None
    return Gio.Settings.new_full(schema, None, None) if schema and schema.has_key("color-scheme") else None


class SystemThemeWatcher:
    """Watch GNOME interface settings and emit dark preference updates."""

    def __init__(self, on_change: Callable[[bool], None]) -> None:
        self._on_change = on_change
        self._interface_settings = _get_interface_settings()
        self._handler_id: int | None = None

    def start(self) -> None:
        if self._interface_settings:
            self._handler_id = self._interface_settings.connect("changed::color-scheme", self._emit)
            self._emit()

    def disconnect(self) -> None:
        if self._interface_settings and self._handler_id:
            self._interface_settings.disconnect(self._handler_id)
            self._handler_id = None

    def _emit(self, *_args: Any) -> None:
        if self._interface_settings:
            self._on_change(self._interface_settings.get_string("color-scheme") == "prefer-dark")
