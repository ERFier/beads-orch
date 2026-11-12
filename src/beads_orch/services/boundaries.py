"""The boundary budget service: data types and parse of the budget (ADR-0170).

Pure: standard library only, no process, no file, no `bd`, no git (ADR-0119). The budget file
lists the private-name crossings that are allowed between modules under its roots (REQ-733);
`parse` reads it into known keys within bounds only (REQ-734). The budget is agent-written
repo content: it is parsed with `tomllib` and never imported, compiled or run.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal

MAX_ROOTS = 20
MAX_ENTRIES = 5000
MAX_NAMES = 200
MAX_STRING = 300

_NAME = re.compile(r"_[A-Za-z0-9_]*")
_DOTTED = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_ENTRY_KEYS = ("module", "owner", "names", "reason")


@dataclass(frozen=True)
class Allow:
    """One budget entry: `module` may use the private `names` of `owner`, for `reason`."""

    module: str
    owner: str
    names: tuple[str, ...]
    reason: str


@dataclass(frozen=True)
class Budget:
    roots: tuple[str, ...]
    allows: tuple[Allow, ...]


@dataclass(frozen=True, order=True)
class Crossing:
    module: str
    owner: str
    name: str


@dataclass(frozen=True)
class Violation:
    kind: Literal["new", "stale", "reason"]
    module: str
    owner: str
    name: str | None
    message: str


@dataclass(frozen=True)
class Found:
    crossings: frozenset[Crossing]
    skipped: tuple[str, ...]


def _is_private(name: str) -> bool:
    """One leading underscore, so neither public nor a dunder (nor a `__mangled` name)."""
    return _NAME.fullmatch(name) is not None and not name.startswith("__")


def _string(value: Any, key: str, *, one_line: bool = False, empty: bool = False) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{key}: must be a string")
    if len(value) > MAX_STRING:
        raise ValueError(f"{key}: longer than {MAX_STRING} characters")
    if not empty and not value.strip():
        raise ValueError(f"{key}: must not be empty")
    if one_line and ("\n" in value or "\r" in value):
        raise ValueError(f"{key}: must be one line")
    return value


def _root(value: Any, key: str) -> str:
    text = _string(value, key)
    if (
        text.startswith(("/", "-", ":"))
        or "\\" in text
        or "\0" in text
        or ".." in text.split("/")
        or text != text.strip()
    ):
        raise ValueError(f"{key}: must be a relative POSIX directory path, got {text!r}")
    return text


def _dotted(value: Any, key: str) -> str:
    text = _string(value, key)
    if _DOTTED.fullmatch(text) is None:
        raise ValueError(f"{key}: must be a dotted module name, got {text!r}")
    return text


def _entry(raw: Any, i: int) -> Allow:
    key = f"allow[{i}]"
    if not isinstance(raw, dict):
        raise ValueError(f"{key}: must be a table")
    for k in raw:
        if k not in _ENTRY_KEYS:
            raise ValueError(f"{key}.{k}: unknown key")
    for k in _ENTRY_KEYS:
        if k not in raw:
            raise ValueError(f"{key}.{k}: missing")
    module = _dotted(raw["module"], f"{key}.module")
    owner = _dotted(raw["owner"], f"{key}.owner")
    names = raw["names"]
    if not isinstance(names, list) or not names:
        raise ValueError(f"{key}.names: must be a non-empty list")
    if len(names) > MAX_NAMES:
        raise ValueError(f"{key}.names: more than {MAX_NAMES} names")
    out: list[str] = []
    for j, name in enumerate(names):
        text = _string(name, f"{key}.names[{j}]")
        if not _is_private(text):
            raise ValueError(
                f"{key}.names: {text!r} must start with exactly one underscore and not be a dunder"
            )
        out.append(text)
    reason = _string(raw["reason"], f"{key}.reason", one_line=True, empty=True)
    return Allow(module, owner, tuple(out), reason)


def parse(text: str) -> Budget:
    """Read a boundary budget (REQ-733); `ValueError` naming the key on anything else."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"not valid TOML: {exc}") from exc
    for key in data:
        if key not in ("roots", "allow"):
            raise ValueError(f"{key}: unknown key")
    roots = data.get("roots")
    if not isinstance(roots, list) or not roots:
        raise ValueError("roots: must be a non-empty list of directories")
    if len(roots) > MAX_ROOTS:
        raise ValueError(f"roots: more than {MAX_ROOTS} roots")
    parsed_roots = tuple(_root(r, f"roots[{i}]") for i, r in enumerate(roots))
    raw_allow = data.get("allow", [])
    if not isinstance(raw_allow, list):
        raise ValueError("allow: must be an array of tables")
    if len(raw_allow) > MAX_ENTRIES:
        raise ValueError(f"allow: more than {MAX_ENTRIES} entries")
    allows: list[Allow] = []
    seen: set[tuple[str, str]] = set()
    for i, raw in enumerate(raw_allow):
        entry = _entry(raw, i)
        pair = (entry.module, entry.owner)
        if pair in seen:
            raise ValueError(
                f"allow[{i}]: pair module={entry.module!r} owner={entry.owner!r} twice"
            )
        seen.add(pair)
        allows.append(entry)
    return Budget(parsed_roots, tuple(allows))


def check(found: Iterable[Crossing], budget: Budget) -> list[Violation]:
    """`new`, `stale` and `reason` violations of the budget (REQ-734), sorted."""
    seen = set(found)
    allowed = {(a.module, a.owner): set(a.names) for a in budget.allows}
    out: list[Violation] = []
    for c in sorted(seen):
        if c.name not in allowed.get((c.module, c.owner), ()):
            out.append(
                Violation(
                    "new",
                    c.module,
                    c.owner,
                    c.name,
                    f"{c.module} uses {c.name} of {c.owner}: use a public name, or add "
                    f"{c.name} to an allow entry for module {c.module} and owner {c.owner} "
                    "with a reason",
                )
            )
    for a in budget.allows:
        for name in dict.fromkeys(a.names):
            if Crossing(a.module, a.owner, name) not in seen:
                out.append(
                    Violation(
                        "stale",
                        a.module,
                        a.owner,
                        name,
                        f"{a.module} no longer uses {name} of {a.owner}: remove {name} "
                        "from the allow entry",
                    )
                )
        if not a.reason.strip():
            out.append(
                Violation(
                    "reason",
                    a.module,
                    a.owner,
                    None,
                    f"the allow entry for module {a.module} and owner {a.owner} "
                    f"({', '.join(a.names)}) has no reason: add a reason",
                )
            )
    out.sort(key=lambda v: (v.module, v.owner, v.kind, v.name or ""))
    return out


def count(found: Found) -> int:
    return len(found.crossings)


def by_owner(found: Found) -> list[tuple[str, int, list[tuple[str, str]]]]:
    """(owner, crossings, [(module, name)]) most crossed first, then by owner."""
    groups: dict[str, list[tuple[str, str]]] = {}
    for c in found.crossings:
        groups.setdefault(c.owner, []).append((c.module, c.name))
    rows = [(owner, len(uses), sorted(uses)) for owner, uses in groups.items()]
    rows.sort(key=lambda row: (-row[1], row[0]))
    return rows
