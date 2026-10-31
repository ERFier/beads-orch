"""Best-effort source locations for layered TOML configuration."""

from __future__ import annotations

import copy
import re
import tomllib
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from typing import Any

from . import confkeys

_SEGMENT = r"""(?:[A-Za-z0-9_-]+|"(?:\\[^\r\n]|[^"\\\r\n])*"|'[^'\r\n]*')"""
_KEY = rf"{_SEGMENT}(?:\s*\.\s*{_SEGMENT})*"
_ASSIGNMENT = re.compile(rf"(?P<key>{_KEY})\s*=\s*(?P<value>.*)", re.DOTALL)


def _statements(text: str) -> Iterator[tuple[int, str]]:
    """Split outside strings/containers, discarding comments but preserving lines."""
    parts: list[str] = []
    line = start_line = 1
    depth = 0
    quote = ""
    i = 0
    while i < len(text):
        char = text[i]
        if quote:
            if quote[0] == '"' and char == "\\" and i + 1 < len(text):
                parts.append(text[i : i + 2])
                line += text[i + 1] == "\n"
                i += 2
                continue
            if text.startswith(quote, i):
                end = i + len(quote)
                if len(quote) == 3:
                    # TOML permits one or two quote characters before the closer.
                    while end < len(text) and text[end] == quote[0]:
                        end += 1
                parts.append(text[i:end])
                i = end
                quote = ""
                continue
            if char == "\n" and len(quote) == 1:
                quote = ""  # Recover from an invalid single-line string.
        elif char == "#":
            end = text.find("\n", i)
            i = len(text) if end == -1 else end
            continue
        elif char in "\"'":
            quote = char * 3 if text.startswith(char * 3, i) else char
            parts.append(quote)
            i += len(quote)
            continue
        elif char in "[{":
            depth += 1
        elif char in "]}":
            depth = max(0, depth - 1)

        if char == "\n":
            line += 1
            if not quote and not depth:
                yield start_line, "".join(parts).strip()
                parts = []
                start_line = line
            else:
                parts.append(char)
        else:
            parts.append(char)
        i += 1
    if parts:
        yield start_line, "".join(parts).strip()


def _key_path(key: str) -> tuple[str, ...] | None:
    """Use stdlib TOML key decoding, including quoted segments and escapes."""
    if re.fullmatch(_KEY, key) is None:
        return None
    try:
        value: Any = tomllib.loads(f"{key} = 0")
    except (ValueError, RecursionError):
        return None
    path: list[str] = []
    while isinstance(value, dict):
        segment, value = next(iter(value.items()))
        path.append(segment)
    return tuple(path)


def _inline_paths(value: str, path: tuple[str, ...]) -> Iterator[tuple[str, ...]]:
    """Walk inline tables iteratively; arrays remain whole leaves."""
    if not value.startswith("{"):
        return
    try:
        parsed = tomllib.loads(f"value = {value}")["value"]
    except (ValueError, RecursionError):
        return
    pending = [(path, parsed)]
    while pending:
        prefix, table = pending.pop()
        if isinstance(table, dict):
            for key, child in table.items():
                child_path = (*prefix, key)
                yield child_path
                if isinstance(child, dict):
                    pending.append((child_path, child))


def locate(text: str) -> dict[str, int]:
    """Return 1-based assignment lines, omitting locations we cannot determine.

    This scanner is not a TOML validator. Malformed statements are ignored and
    never prevent the caller from loading configuration or reporting its errors.
    Arrays of tables have one location, at their first header, rather than
    locations for individual elements.
    """
    locations: dict[str, int] = {}
    table: tuple[str, ...] | None = ()
    arrays: set[tuple[str, ...]] = set()
    for line, statement in _statements(text):
        if statement.startswith("["):
            array = statement.startswith("[[")
            opening, closing = ("[[", "]]") if array else ("[", "]")
            table = (
                _key_path(statement[len(opening) : -len(closing)].strip())
                if statement.endswith(closing)
                else None
            )
            if table is not None and array:
                if not any(table[: len(parent)] == parent for parent in arrays):
                    locations.setdefault(".".join(table), line)
                arrays.add(table)
            continue
        if table is None or any(table[: len(parent)] == parent for parent in arrays):
            continue
        match = _ASSIGNMENT.fullmatch(statement)
        if match is None:
            continue
        key = _key_path(match["key"])
        if key is None:
            continue
        path = (*table, *key)
        locations[".".join(path)] = line
        for child in _inline_paths(match["value"], path):
            locations[".".join(child)] = line
    return locations


# --- merging (ADR-0086, Decisions 2, 3, 7) ---------------------------------

STRICT_SCOPES = frozenset({"user", "team", "repo"})
_RESERVED = "layer"
_MAX_TEXT = 120


@dataclass(frozen=True)
class Layer:
    """One parsed configuration file. A repo layer's data keys carry `repos.<db>.`."""

    scope: str
    source: str
    data: dict
    lines: dict[str, int]
    repo: str | None = None


class LayerError(ValueError):
    """A layer breaks a scope, catalog or lock rule."""

    def __init__(self, source: str, line: int | None, key: str, message: str) -> None:
        self.source = source
        self.line = line
        self.key = _clean(key)
        self.message = message
        super().__init__(f"{source}:{'?' if line is None else line}: {message}")


@dataclass
class Setting:
    """Provenance of one leaf: where it was set, what it replaced and what locks it."""

    scope: str
    source: str
    line: int | None
    value: Any
    overrides: list[Setting] = field(default_factory=list)
    locked_by: tuple[str, int | None] | None = None
    unset: bool = False


@dataclass
class Merged:
    data: dict
    settings: dict[str, Setting]


def _clean(text: object) -> str:
    """Make file-derived text safe for a message: mask control characters, cut long text."""
    out = "".join("?" if unicodedata.category(ch) in ("Cc", "Zl", "Zp") else ch for ch in str(text))
    return out if len(out) <= _MAX_TEXT else out[:_MAX_TEXT] + "..."


_MAX_DEPTH = 32


def _data_leaves(layer: Layer) -> Iterator[tuple[str, Any]]:
    """Scalars, arrays and arrays of tables are leaves; tables are walked iteratively."""
    stack: list[tuple[str, Iterator[tuple[Any, Any]], int]] = [
        ("", iter([(k, v) for k, v in layer.data.items() if k != _RESERVED]), 1)
    ]
    while stack:
        prefix, items, depth = stack[-1]
        for key, value in items:
            path = f"{prefix}{key}"
            if isinstance(value, dict):
                if depth >= _MAX_DEPTH:
                    raise LayerError(
                        layer.source, layer.lines.get(path), path[:_MAX_TEXT], "nesting too deep"
                    )
                stack.append((f"{path}.", iter(list(value.items())), depth + 1))
                break
            yield path, value
        else:
            stack.pop()


def _scope_text(path: str, scope: str) -> str:
    key = confkeys.lookup(path)
    allowed = key.allowed_scopes() if key else ()
    return (
        f"{_clean(path)} may not be set in the {scope} scope "
        f"(allowed: {', '.join(allowed) or 'none'})"
    )


def _prefix_allows(path: str, scope: str) -> bool:
    """A table prefix may be locked or unset only if the scope may set every key below it."""
    parts = tuple(path.split("."))
    below = [
        k
        for k in confkeys.KEYS
        if len(parts) < len(pattern := tuple(k.path.split(".")))
        and confkeys._matches(pattern[: len(parts)], parts)
    ]
    return bool(below) and all(scope in k.allowed_scopes() for k in below)


def _may_set(path: str, scope: str) -> bool:
    if confkeys.lookup(path) is not None:
        return confkeys.allowed(path, scope)
    return confkeys.is_prefix(path) and _prefix_allows(path, scope)


def _declared(path: str) -> bool:
    return confkeys.lookup(path) is not None or confkeys.is_prefix(path)


def _layer_lists(layer: Layer) -> dict[str, list[str]]:
    """The validated `[layer]` table with keys as given in the file."""
    table = layer.data.get(_RESERVED)
    if table is None:
        return {}
    where = layer.lines.get(_RESERVED)

    def fail(key: str, text: str) -> LayerError:
        return LayerError(layer.source, layer.lines.get(key, where), key, text)

    if not isinstance(table, dict):
        raise fail(_RESERVED, "[layer] must be a table")
    out: dict[str, list[str]] = {}
    for name, value in table.items():
        key = f"{_RESERVED}.{name}"
        if name not in ("unset", "lock"):
            raise fail(key, f"unknown key {_clean(key)} (only layer.unset and layer.lock)")
        if (
            not isinstance(value, list)
            or not all(isinstance(v, str) for v in value)
            or not all(v and all(v.split(".")) for v in value)
        ):
            raise fail(key, f"{key} must be an array of dotted keys")
        if any("*" in v.split(".") for v in value):
            raise fail(key, f"{key} must not contain wildcard segments")
        out[name] = value
    return out


def _absolute(layer: Layer, key: str) -> str:
    return f"repos.{layer.repo}.{key}" if layer.repo is not None else key


def check_layer(layer: Layer, *, strict: bool) -> None:
    """Validate one layer against the catalog; raise LayerError on the first problem."""
    lists = _layer_lists(layer)
    for name, keys in lists.items():
        for rel in keys:
            path = _absolute(layer, rel)
            line = layer.lines.get(f"{_RESERVED}.{name}")
            if not _declared(path):
                raise LayerError(
                    layer.source, line, path, f"unknown key {_clean(path)} in layer.{name}"
                )
            if not _may_set(path, layer.scope):
                raise LayerError(layer.source, line, path, _scope_text(path, layer.scope))
    own = f"repos.{layer.repo}" if layer.scope == "repo" else None
    for path, _value in _data_leaves(layer):
        line = layer.lines.get(path)
        if layer.scope == "repo" and (own is None or not _under(path, own)):
            raise LayerError(
                layer.source, line, path, f"{_clean(path)} is outside this repo ({_clean(own)})"
            )
        if confkeys.lookup(path) is None:
            if strict:
                raise LayerError(layer.source, line, path, f"unknown key {_clean(path)}")
            continue
        if not confkeys.allowed(path, layer.scope):
            raise LayerError(layer.source, line, path, _scope_text(path, layer.scope))


def _under(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + ".")


def _set_path(data: dict, path: str, value: Any) -> None:
    parts = path.split(".")
    node = data
    for part in parts[:-1]:
        child = node.get(part)
        if not isinstance(child, dict):
            child = node[part] = {}
        node = child
    node[parts[-1]] = value


def _drop_path(data: dict, path: str) -> None:
    parts = path.split(".")
    trail: list[tuple[dict, str]] = []
    node = data
    for part in parts[:-1]:
        child = node.get(part)
        if not isinstance(child, dict):
            return
        trail.append((node, part))
        node = child
    node.pop(parts[-1], None)
    for parent, part in reversed(trail):
        if parent[part]:
            break
        del parent[part]


def _flat(setting: Setting) -> Setting:
    return replace(setting, overrides=[])


def _violation(
    locks: dict[str, tuple[str, int | None]], layer: Layer, path: str, line: int | None, *, rm: bool
) -> None:
    for locked, (src, lline) in locks.items():
        if _under(path, locked) or _under(locked, path):
            raise LayerError(
                layer.source,
                line,
                path,
                f"{_clean(path)} may not be {'unset' if rm else 'set'}: "
                f"{_clean(locked)} is locked by {_clean(src)}:{'?' if lline is None else lline}",
            )


def merge(layers: list[Layer]) -> Merged:
    """Merge layers in the given order (ADR-0086); defaults never enter `data`."""
    data: dict = {}
    settings: dict[str, Setting] = {}
    locks: dict[str, tuple[str, int | None]] = {}
    for layer in layers:
        check_layer(layer, strict=layer.scope in STRICT_SCOPES)
        lists = _layer_lists(layer)
        unset_line = layer.lines.get(f"{_RESERVED}.unset")
        for rel in lists.get("unset", []):
            path = _absolute(layer, rel)
            _violation(locks, layer, path, unset_line, rm=True)
            gone = [k for k in settings if _under(k, path)]
            removed = [_flat(settings.pop(k)) for k in gone]
            _drop_path(data, path)
            settings[path] = Setting(
                layer.scope, layer.source, unset_line, None, removed, None, unset=True
            )
        for path, value in _data_leaves(layer):
            line = layer.lines.get(path)
            _violation(locks, layer, path, line, rm=False)
            replaced = [_flat(settings.pop(k)) for k in [k for k in settings if _under(k, path)]]
            parts = path.split(".")
            for i in range(1, len(parts)):  # a scalar above a new table gives way to it
                above = ".".join(parts[:i])
                if above in settings and not settings[above].unset:
                    replaced.append(_flat(settings.pop(above)))
            if path in settings:
                replaced.insert(0, _flat(settings[path]))
            _set_path(data, path, copy.deepcopy(value))
            settings[path] = Setting(layer.scope, layer.source, line, value, replaced)
        lock_line = layer.lines.get(f"{_RESERVED}.lock")
        for rel in lists.get("lock", []):
            locks.setdefault(_absolute(layer, rel), (layer.source, lock_line))
        for locked, by in locks.items():
            for key, setting in settings.items():
                if _under(key, locked) and setting.locked_by is None:
                    setting.locked_by = by
    return Merged(data, settings)


def effective(merged: Merged, path: str) -> Setting:
    """The setting that wins for `path`; the catalog default is scope `orch`."""
    setting = merged.settings.get(path)
    if setting is not None and not setting.unset:
        return setting
    if setting is None:
        parts = path.split(".")
        for i in range(len(parts) - 1, 0, -1):
            cover = merged.settings.get(".".join(parts[:i]))
            if cover is not None and cover.unset:
                setting = cover
                break
    key = confkeys.lookup(path)
    overrides = [_flat(setting)] if setting is not None else []
    if key is not None and key.default is not confkeys.NO_DEFAULT:
        return Setting("orch", "catalog", None, copy.deepcopy(key.default), overrides)
    if setting is not None:
        return setting
    return Setting("orch", "catalog", None, None, [], None, unset=True)
