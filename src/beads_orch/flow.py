"""Pure dispatch stages and ordering over rows and state (ADR-0021)."""

from __future__ import annotations

from collections.abc import Callable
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
    """Return a new list ordered by stage, then position in bd ready."""
    return sorted(rows, key=lambda c: (stage(c, s, open_rows), c.index))
