"""The size budget service: parse, count, check and excess (ADR-0169, REQ-727, REQ-728).

Pure: standard library only, no process, no file, no `bd`, no git (ADR-0119). The budget file
is agent-written repo content, so `parse` accepts only known keys within fixed bounds and a
hostile file cannot grow the input. Patterns are matched with `fnmatch.fnmatchcase` on the
repo-relative POSIX path (`*` also matches `/`); a file belongs to the first matching group and
files no group matches are not measured.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Any, Literal

MAX_GROUPS = 50
MAX_PATTERNS = 20
MAX_ENTRIES = 2000
MAX_STRING = 300
MAX_LINES = 1_000_000
MAX_SLACK = 10_000
DEFAULT_SLACK = 50

Kind = Literal["over", "stale", "loose", "reason"]


@dataclass(frozen=True)
class Group:
    """A limit for every file one of the patterns matches."""

    include: tuple[str, ...]
    lines: int


@dataclass(frozen=True)
class Entry:
    """A reasoned exception: a file allowed above its group limit up to `lines`."""

    path: str
    lines: int
    reason: str


@dataclass(frozen=True)
class Budget:
    groups: tuple[Group, ...]
    slack: int
    files: Mapping[str, Entry]


@dataclass(frozen=True)
class Violation:
    kind: Kind
    path: str
    lines: int | None
    budget: int | None
    message: str


@dataclass(frozen=True)
class FileExcess:
    path: str
    lines: int
    limit: int
    budget: int | None
    reason: str | None

    @property
    def excess(self) -> int:
        return self.lines - self.limit


def _int(value: Any, key: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{key}: must be an integer")
    if not low <= value <= high:
        raise ValueError(f"{key}: must be between {low} and {high}")
    return value


def _string(value: Any, key: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{key}: must be a string")
    if len(value) > MAX_STRING:
        raise ValueError(f"{key}: longer than {MAX_STRING} characters")
    return value


def _table(value: Any, key: str, allowed: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{key}: must be a table")
    for name in value:
        if name not in allowed:
            raise ValueError(f"{key}.{name}: unknown key")
    return value


def _group(raw: Any, key: str) -> Group:
    table = _table(raw, key, ("include", "lines"))
    if "include" not in table:
        raise ValueError(f"{key}.include: missing")
    if "lines" not in table:
        raise ValueError(f"{key}.lines: missing")
    patterns = table["include"]
    if not isinstance(patterns, list) or not patterns:
        raise ValueError(f"{key}.include: must be a non-empty list of strings")
    if len(patterns) > MAX_PATTERNS:
        raise ValueError(f"{key}.include: more than {MAX_PATTERNS} patterns")
    include = tuple(_string(p, f"{key}.include") for p in patterns)
    return Group(include, _int(table["lines"], f"{key}.lines", 1, MAX_LINES))


def _entry(path: str, raw: Any) -> Entry:
    key = f'files."{path}"'
    table = _table(raw, key, ("lines", "reason"))
    if "lines" not in table:
        raise ValueError(f"{key}.lines: missing")
    lines = _int(table["lines"], f"{key}.lines", 1, MAX_LINES)
    reason = _string(table.get("reason", ""), f"{key}.reason")
    if "\n" in reason or "\r" in reason:
        raise ValueError(f"{key}.reason: must be one line")
    return Entry(path, lines, reason)


def parse(text: str) -> Budget:
    """Parse a size budget; raise ValueError naming the offending key."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"not valid TOML: {exc}") from exc
    _table(data, "budget", ("slack", "limit", "files"))
    slack = _int(data.get("slack", DEFAULT_SLACK), "slack", 0, MAX_SLACK)
    raw_groups = data.get("limit", [])
    if not isinstance(raw_groups, list):
        raise ValueError("limit: must be an array of tables")
    if len(raw_groups) > MAX_GROUPS:
        raise ValueError(f"limit: more than {MAX_GROUPS} groups")
    groups = tuple(_group(g, f"limit[{i}]") for i, g in enumerate(raw_groups))
    raw_files = data.get("files", {})
    if not isinstance(raw_files, dict):
        raise ValueError("files: must be a table")
    if len(raw_files) > MAX_ENTRIES:
        raise ValueError(f"files: more than {MAX_ENTRIES} entries")
    files: dict[str, Entry] = {}
    for path, raw in raw_files.items():
        if len(path) > MAX_STRING:
            raise ValueError(f"files: path longer than {MAX_STRING} characters")
        files[path] = _entry(path, raw)
    return Budget(groups, slack, files)


def group_of(path: str, budget: Budget) -> Group | None:
    """The first group with a pattern that matches the path."""
    for group in budget.groups:
        if any(fnmatchcase(path, pattern) for pattern in group.include):
            return group
    return None


def count_lines(data: bytes) -> int:
    """Physical lines: newlines, plus one when the content does not end with one."""
    return data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)


def check(sizes: Mapping[str, int], budget: Budget) -> list[Violation]:
    """The findings of REQ-728, sorted by path then kind.

    A file is measured when it is in `sizes` and a group matches it; only measured files
    can be over, loose or lack a reason, and an entry is stale unless it is measured and
    above its group limit with an entry above that limit.
    """
    found: list[Violation] = []
    for path, lines in sizes.items():
        group = group_of(path, budget)
        if group is None:
            continue
        entry = budget.files.get(path)
        if entry is None:
            if lines > group.lines:
                found.append(
                    Violation(
                        "over",
                        path,
                        lines,
                        group.lines,
                        f"{path} has {lines} lines, above the limit of {group.lines}: "
                        f"shrink the file or add a files entry with a reason",
                    )
                )
        elif lines > entry.lines:
            found.append(
                Violation(
                    "over",
                    path,
                    lines,
                    entry.lines,
                    f"{path} has {lines} lines, above its entry of {entry.lines}: "
                    f"shrink the file or raise the entry",
                )
            )
    for path, entry in budget.files.items():
        group = group_of(path, budget)
        measured = group is not None and path in sizes
        size: int | None = sizes[path] if measured else None
        if group is None or size is None:
            found.append(
                Violation(
                    "stale",
                    path,
                    None,
                    entry.lines,
                    f"{path} is not measured, but has an entry of {entry.lines}: remove the entry",
                )
            )
        elif size <= group.lines:
            found.append(
                Violation(
                    "stale",
                    path,
                    size,
                    entry.lines,
                    f"{path} has {size} lines, not above its limit of {group.lines}, "
                    f"but has an entry of {entry.lines}: remove the entry",
                )
            )
        elif entry.lines <= group.lines:
            found.append(
                Violation(
                    "stale",
                    path,
                    size,
                    entry.lines,
                    f"{path} has {size} lines, but its entry of {entry.lines} is not above "
                    f"its limit of {group.lines}: remove the entry",
                )
            )
        if size is not None and entry.lines - size > budget.slack:
            found.append(
                Violation(
                    "loose",
                    path,
                    size,
                    entry.lines,
                    f"{path} has {size} lines, {entry.lines - size} below its entry of "
                    f"{entry.lines} (slack {budget.slack}): lower the entry to {size}",
                )
            )
        if not entry.reason.strip():
            if size is None:
                reason_text = (
                    f"{path} is not measured and has an entry of {entry.lines} without a reason: "
                    f"add a one-line reason"
                )
            else:
                reason_text = (
                    f"{path} has {size} lines and an entry of {entry.lines} without a reason: "
                    f"add a one-line reason"
                )
            found.append(Violation("reason", path, size, entry.lines, reason_text))
    return sorted(found, key=lambda v: (v.path, v.kind))


def excess(sizes: Mapping[str, int], budget: Budget) -> list[FileExcess]:
    """Measured files above their group limit, largest excess first, then by path."""
    out: list[FileExcess] = []
    for path, size in sizes.items():
        group = group_of(path, budget)
        if group is None or size <= group.lines:
            continue
        entry = budget.files.get(path)
        out.append(
            FileExcess(
                path,
                size,
                group.lines,
                entry.lines if entry else None,
                entry.reason if entry else None,
            )
        )
    return sorted(out, key=lambda f: (-f.excess, f.path))
