"""Pure dispatch stages and ordering over rows and state (ADR-0021)."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import NamedTuple

from .config import key, root_of


class Candidate(NamedTuple):
    db: str
    issue: dict  # the full row (loop._full)
    role: str
    kind: str  # C.roles[role].get("kind", "")
    index: int  # position in this db's bd ready list
    spec_key: str | None  # specs.spec_ref(issue, db).key, or None


STAGES = ("review", "rework", "in flight", "new")  # stage n is STAGES[n - 1]


def trees(db: str, tid: str, s: dict) -> set[str]:
    """Return the hierarchy and unfinished changes containing a ticket."""
    result = {"root:" + (root_of(tid) or tid)}
    specs = s.get("specs", {})
    if not isinstance(specs, dict):
        return result
    for k, rec in specs.items():
        if not isinstance(k, str) or not k.startswith(db + ":") or not isinstance(rec, dict):
            continue
        done = rec.get("done", False)
        if not isinstance(done, bool) or done:
            continue
        tickets = rec.get("tickets")
        epic = rec.get("epic")
        if (isinstance(tickets, dict) and tid in tickets) or (
            isinstance(epic, str) and bool(epic) and tid.startswith(epic + ".")
        ):
            result.add("change:" + k)
    return result


def stage(c: Candidate, s: dict, open_rows: list[dict]) -> int:
    """Classify a candidate from its kind and state, without creating entries."""
    if c.kind == "review":
        return 1
    tid = c.issue["id"]
    tickets = s.get("tickets", {})
    st = tickets.get(key(c.db, tid), {})
    if any(st.get(field, 0) > 0 for field in ("attempts", "review_rounds", "sendbacks")):
        return 2
    own_trees = trees(c.db, tid, s)
    for other in open_rows:
        oid = other["id"]
        if (
            oid != tid
            and tickets.get(key(c.db, oid), {}).get("branch")
            and trees(c.db, oid, s) & own_trees
        ):
            return 3
    return 4


def order(
    rows: list[Candidate],
    s: dict,
    open_rows: list[dict],
    expedited: list[dict],
    wip: Callable[[], bool],
) -> list[Candidate]:
    """Return a new list ordered by stage, then position in bd ready.

    Non-expedited stage-4 rows are dropped while wip() holds; wip is called at most once.
    """
    staged = sorted(((stage(c, s, open_rows), c) for c in rows), key=lambda p: (p[0], p[1].index))
    if any(n == 4 for n, _ in staged) and wip():
        staged = [p for p in staged if p[0] != 4]
    return [c for _, c in staged]


def waiting(open_by_db: dict[str, list[dict]], has: Callable[[str, dict, str], bool]) -> list[str]:
    """Return the sorted keys of open tickets awaiting review or merge in every database."""
    return sorted(
        key(db, x["id"])
        for db, rows in open_by_db.items()
        for x in rows
        if has(db, x, "awaiting-review") or has(db, x, "ready-to-merge")
    )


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


def one_line(text: str, n: int = 80) -> str:
    """Return the first line of untrusted text, made printable and cut to n characters."""
    if text is None:
        return ""
    lines = str(text).splitlines()
    first = lines[0] if lines else ""
    return "".join(ch if ch.isprintable() else "?" for ch in first)[:n]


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
