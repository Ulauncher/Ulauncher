from __future__ import annotations

from pathlib import Path

from ulauncher.data import JsonConf, JsonKeyValueConf
from ulauncher.utils.json_utils import json_load_dict, json_save


class TestJsonKeyValueConf:
    def test_save(self, tmp_path: Path) -> None:
        json_file = str(tmp_path / "jsonkvconf.json")

        class Store(JsonKeyValueConf[str]):
            pass

        store = Store.load(json_file)
        store["asdf"] = "xyz"
        store.save()
        assert json_load_dict(json_file) == {"asdf": "xyz"}

        store.save({"asdf": "zyx"})
        assert json_load_dict(json_file) == {"asdf": "zyx"}

        store.save(asdf="yxz")
        assert json_load_dict(json_file) == {"asdf": "yxz"}

    def test_save_preserves_insertion_order(self, tmp_path: Path) -> None:
        json_file = tmp_path / "jsonkvconf.json"

        class Store(JsonKeyValueConf[str]):
            pass

        store = Store.load(str(json_file))
        store["z"] = "last"
        store["a"] = "first"
        store.save()

        assert json_file.read_text() == '{\n  "z": "last",\n  "a": "first"\n}'

    def test_value_coercion(self, tmp_path: Path) -> None:
        json_file = str(tmp_path / "jsonkvconf.json")

        class Record(JsonConf):
            value: str = ""

        class Store(JsonKeyValueConf[Record]):
            _value_type = Record

        store = Store.load(json_file)
        store["one"] = {"value": "1"}
        assert isinstance(store["one"], Record)
        assert store["one"].value == "1"

        store.save()
        assert json_load_dict(json_file) == {"one": {"value": "1"}}

    def test_none_value_deletes_key(self) -> None:
        class Store(JsonKeyValueConf[str]):
            pass

        store = Store({"custom": "value"})

        store["custom"] = None

        assert "custom" not in store

        store["custom"] = None

    def test_file_cache(self, tmp_path: Path) -> None:
        json_file = str(tmp_path / "jsonkvconf.json")

        class C1(JsonKeyValueConf[str]):
            pass

        class C2(JsonKeyValueConf[str]):
            pass

        c1 = C1.load(json_file)
        c2a = C2.load(json_file)
        c2b = C2.load(json_file)
        c2a["unique_cache_key"] = "1"
        assert "unique_cache_key" not in c1
        assert "unique_cache_key" in c2a
        assert "unique_cache_key" in c2b

    def test_load_is_lazy(self, tmp_path: Path) -> None:
        json_file = str(tmp_path / "jsonkvconf.json")

        class Store(JsonKeyValueConf[int]):
            pass

        json_save({"a": 1}, json_file)
        store = Store.load(json_file)
        assert store["a"] == 1

        json_save({"a": 2}, json_file)
        store_again = Store.load(json_file)
        assert store_again["a"] == 1  # not re-read
        assert id(store) == id(store_again)

    def test_load_force_reads_file(self, tmp_path: Path) -> None:
        json_file = str(tmp_path / "jsonkvconf.json")

        class Store(JsonKeyValueConf[int]):
            pass

        json_save({"a": 1}, json_file)
        store = Store.load(json_file)
        assert store["a"] == 1

        json_save({"a": 2}, json_file)
        Store.load(json_file, force=True)
        assert store["a"] == 2

    def test_coerce_value_skips_if_already_correct_type(self) -> None:
        class PathStore(JsonKeyValueConf[Path]):
            _value_type = Path

        store = PathStore()
        existing = Path("/tmp/test")
        store["key"] = existing
        assert store["key"] is existing

    def test_subclass_of_subclass_coerces_values(self) -> None:
        class Store(JsonKeyValueConf[Path]):
            _value_type = Path

        class SubStore(Store):
            pass

        sub = SubStore()
        sub["key"] = "/tmp/test"  # type: ignore[assignment]
        assert isinstance(sub["key"], Path)

    def test_load_force_removes_deleted_keys(self, tmp_path: Path) -> None:
        json_file = str(tmp_path / "jsonkvconf.json")

        class Store(JsonKeyValueConf[int]):
            pass

        json_save({"a": 1, "b": 2}, json_file)
        store = Store.load(json_file)
        assert dict(store.items()) == {"a": 1, "b": 2}

        json_save({"a": 3}, json_file)
        Store.load(json_file, force=True)
        assert dict(store.items()) == {"a": 3}
