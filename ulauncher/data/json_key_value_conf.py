from __future__ import annotations

# MutableMapping from typing (not collections.abc) supports subscript syntax on Python 3.8 for class bases.
from typing import TYPE_CHECKING, Any, ClassVar, Iterator, MutableMapping, TypeVar

from ulauncher.data._file_cache import _load_cached_file_instance, _save_cached_file_instance

if TYPE_CHECKING:
    from typing_extensions import Self

V = TypeVar("V")


class JsonKeyValueConf(MutableMapping[str, V]):
    """File-backed mapping config for JSON objects with arbitrary string keys."""

    # Set this when the values aren't plain JSON types, so raw values are converted to it.
    _value_type: ClassVar[type[Any] | None] = None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._data: dict[str, V] = {}
        self.update(*args, **kwargs)

    def __getitem__(self, key: str) -> V:
        return self._data[key]

    def __setitem__(self, key: str, value: Any) -> None:
        # None is treated as a delete signal rather than stored, matching the pattern used in
        # the preferences UI where setting a key to None removes it from the config.
        if value is None:
            self._data.pop(key, None)
            return
        if self._value_type and not isinstance(value, self._value_type):
            value = self._value_type(value)
        self._data[key] = value

    def __delitem__(self, key: str) -> None:
        del self._data[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)

    def __repr__(self) -> str:
        return repr(self._data)

    @classmethod
    def load(cls, path: str, *, force: bool = False) -> Self:
        return _load_cached_file_instance(cls, path, force=force)

    def save(self, *args: Any, **kwargs: Any) -> bool:
        self.update(*args, **kwargs)
        return _save_cached_file_instance(self, dict(self.items()))
