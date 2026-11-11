"""The typed field reader shared by the unit stores (ADR-0124, ADR-0131).

A store gives its table of known fields (field -> kind of its stored value; `?` marks a field
that may be None; `any` accepts every value and leaves the check to the caller). A value of the
wrong type reads as the field's default and is logged once per entry key and field per process.
Module-level imports stay at `core` and `util`.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

from ..core.units import RECORD_SCHEMA
from ..platform.util import log

META = ("version", "schema")

#: (entry key, field) pairs already logged as malformed in this process.
_LOGGED: set[tuple[str, str]] = set()


def valid(kind: str, value: object) -> bool:
    if kind == "any":
        return True
    if value is None:
        return kind.endswith("?")
    base = kind.rstrip("?")
    if base == "int":
        return isinstance(value, int) and not isinstance(value, bool)
    if base == "bool":
        return isinstance(value, bool)
    if base == "str":
        return isinstance(value, str)
    if base == "map":
        return isinstance(value, Mapping)
    return isinstance(value, (list, tuple)) and all(isinstance(v, str) for v in value)


def default(kind: str) -> object:
    if kind == "int":
        return 0
    if kind == "strs":
        return ()
    return None


def thaw(value: Any) -> Any:
    """Copy a record value back into plain dicts and lists for JSON."""
    if isinstance(value, Mapping):
        return {k: thaw(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [thaw(v) for v in value]
    return copy.deepcopy(value)


def malformed(entry_key: str, field: str, value: object) -> None:
    if (entry_key, field) in _LOGGED:
        return
    _LOGGED.add((entry_key, field))
    log(f"state: {entry_key} {field} malformed ({type(value).__name__}); read as default")


def read_fields(entry_key: str, raw: object, kinds: Mapping[str, str]) -> dict[str, Any]:
    """Typed fields of a stored entry; a malformed value reads as the field's default."""
    if not isinstance(raw, dict):
        malformed(entry_key, "entry", raw)
        raw = {}
    out: dict[str, Any] = {}
    for name, kind in kinds.items():
        if name not in raw:
            out[name] = default(kind)
        elif valid(kind, raw[name]):
            out[name] = raw[name]
        else:
            malformed(entry_key, name, raw[name])
            out[name] = default(kind)
    for name in META:
        value = raw.get(name)
        if name in raw and not valid("int", value):
            malformed(entry_key, name, value)
            value = None
        out[name] = (
            value
            if isinstance(value, int) and value >= 1
            else (1 if name == "version" else RECORD_SCHEMA)
        )
    out["extra"] = {k: v for k, v in raw.items() if k not in kinds and k not in META}
    return out
