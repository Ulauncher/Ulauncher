# JsonKeyValueConf

File-backed mapping config for JSON objects with arbitrary string keys and uniformly-typed values. Lives in `ulauncher/data/json_key_value_conf.py` alongside `JsonConf` in `ulauncher/data/json_conf.py`, sharing the same file-instance cache.

## When to Use

Use `JsonKeyValueConf[V]` when:

- The JSON file is a flat key/value object (not a fixed set of named fields)
- All values have the same type `V`
- Keys are added/removed dynamically at runtime

Use [`JsonConf`](json_conf.md) instead for files with a known set of named fields.

## Example

```python
from ulauncher.data import JsonConf, JsonKeyValueConf


class Record(JsonConf):
    name = ""


class Store(JsonKeyValueConf[Record]):
    _value_type = Record


store = Store.load("/path/to/store.json")
store["key"] = {"name": "example"}  # raw dict is coerced to Record
store.save()
```

## Key Features

- **Value coercion** - set `_value_type` when the values aren't plain JSON types. Raw values are then passed through its constructor on `__setitem__`, and instances of it are stored as-is. Without it, values are stored as they are.
- **`None`-as-delete** - assigning `None` to a key removes it instead of storing `None`.
- **Sync-on-reload** - when a read actually happens (the first `load()` for a path, or any `load(..., force=True)`), all keys are replaced with the file contents and keys absent from the file are dropped from the in-memory instance. Cached `load()` calls don't re-read, so they don't resync. (`JsonConf` merges on read instead - absent keys are left untouched.)
- **Instance deduplication** - same cache behaviour as `JsonConf`: multiple `load()` calls for the same path and class return the same instance.
- **Value fields need defaults** - a `JsonConf` value type must default every field, same as [`JsonConf`](json_conf.md#field-defaults). Coercion and sync feed it partial data.
