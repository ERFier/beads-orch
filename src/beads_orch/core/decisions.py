"""Decision entries: ids, titles, digests, shape checks; pure (ADR-0168)."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date as _date

_ID_RE = re.compile(r"[A-Za-z0-9_./:\[\]-]{1,200}")


_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


_TITLE_MAX = 80


def _id_ok(x: object) -> bool:
    return isinstance(x, str) and _ID_RE.fullmatch(x) is not None and not x.startswith("-")


def digest(title: str, description: str) -> str:
    return hashlib.sha256((title + "\n" + description).encode()).hexdigest()


def _title(text: str) -> str:
    if len(text) <= _TITLE_MAX:
        return text
    cut = text[:_TITLE_MAX]
    if text[_TITLE_MAX] != " " and " " in cut:
        cut = cut[: cut.rindex(" ")]
    return cut.rstrip()


def _day_ok(x: object) -> bool:
    if not (isinstance(x, str) and _DATE_RE.fullmatch(x)):
        return False
    try:
        _date.fromisoformat(x)
    except ValueError:
        return False
    return True


DECISIONS_MAX = 6000


_LIST_MAX = 5


def _list_of(raw: object, name: str) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError(f"decision: {name} must be a list")
    if len(raw) > _LIST_MAX:
        raise ValueError(f"decision: {name} has more than {_LIST_MAX} entries")
    if not all(isinstance(x, str) for x in raw):
        raise ValueError(f"decision: {name} must hold strings")
    if len(set(raw)) != len(raw):
        raise ValueError(f"decision: {name} has duplicates")
    return list(raw)


@dataclass(frozen=True)
class Entry:
    key: str
    date: str
    adr: str | None
    text: str
