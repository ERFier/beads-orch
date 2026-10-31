"""Best-effort source locations for layered TOML configuration."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterator
from typing import Any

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
