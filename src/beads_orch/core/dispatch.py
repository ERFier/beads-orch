"""Dispatch candidates, stages, name and expedite-mark checks; pure (ADR-0021, ADR-0168)."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import NamedTuple


class Candidate(NamedTuple):
    db: str
    issue: dict  # the full row (loop._full)
    role: str
    kind: str  # C.roles[role].get("kind", "")
    # position in this db's bd ready list
    index: int  # type: ignore[assignment]
    spec_key: str | None  # specs.spec_ref(issue, db).key, or None


STAGES = ("review", "rework", "in flight", "new")  # stage n is STAGES[n - 1]


def valid_mark(mark: object) -> bool:
    """Return whether an expedite mark has the known string fields and kind."""
    return (
        isinstance(mark, dict)
        and all(isinstance(mark.get(field), str) for field in ("db", "kind", "id", "since"))
        and mark["kind"] in ("ticket", "change")
    )


_valid_mark = valid_mark  # old name (ADR-0025)


HOLD_EXEMPT_KINDS = ("review", "answer", "rank")


def held_kind(c: Candidate) -> bool:
    """Return True when the WIP limit holds a candidate of this kind (REQ-553)."""
    return c.kind not in HOLD_EXEMPT_KINDS


_CHANGE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")


def check_change_name(name: str) -> str:
    """Return a valid OpenSpec change name unchanged, else raise ValueError."""
    if (
        not isinstance(name, str)
        or not _CHANGE_NAME.fullmatch(name)
        or ".." in name
        or name == "archive"
    ):
        raise ValueError(f"invalid change name: {name!r}")
    return name


def age_text(ts: str | None, now: datetime) -> str:
    """Format now - ts as <m>m, <h>h<mm>m or <d>d<h>h; ? when ts is missing or unparseable."""
    if not ts or not isinstance(ts, str):
        return "?"
    try:
        then = datetime.fromisoformat(ts.strip())
    except ValueError:
        return "?"
    if then.tzinfo is None:
        then = then.replace(tzinfo=UTC)
    minutes = max(0, int((now - then).total_seconds() // 60))
    if minutes < 60:
        return f"{minutes}m"
    hours, mm = divmod(minutes, 60)
    if hours < 24:
        return f"{hours}h{mm:02d}m"
    days, h = divmod(hours, 24)
    return f"{days}d{h}h"
