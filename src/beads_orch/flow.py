"""Pure dispatch stages and ordering over rows and state (ADR-0021)."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import NamedTuple

from .config import key, root_of
from .store.tickets import tickets as ticket_repo


class Candidate(NamedTuple):
    db: str
    issue: dict  # the full row (loop._full)
    role: str
    kind: str  # C.roles[role].get("kind", "")
    # position in this db's bd ready list
    index: int  # type: ignore[assignment]
    spec_key: str | None  # specs.spec_ref(issue, db).key, or None


_PROPOSAL_ID = re.compile(r"[A-Za-z0-9_./:\[\]-]{1,200}")  # same shape as gitops._ID_OK


def active_proposal(s: dict, db: str) -> dict | None:
    """The `proposal` of an active pipeline run in db (shape-checked read), else None."""
    pipe = s.get("pipeline")
    e = pipe.get(db) if isinstance(pipe, dict) else None
    if not isinstance(e, dict) or e.get("state") == "done":
        return None
    p = e.get("proposal")
    if not isinstance(p, dict):
        return None
    tid = p.get("ticket")
    if not isinstance(tid, str) or tid.startswith("-") or not _PROPOSAL_ID.fullmatch(tid):
        return None
    return p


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
    if c.kind in ("review", "answer"):  # both finish work already in flight
        return 1
    tid = c.issue["id"]
    repo = ticket_repo(s)
    st = repo.get(c.db, tid)
    if st is not None and any(
        getattr(st, field) > 0 for field in ("attempts", "review_rounds", "sendbacks")
    ):
        return 2
    proposal = active_proposal(s, c.db)
    if proposal is not None and proposal["ticket"] == tid:
        return 3
    own_trees = trees(c.db, tid, s)
    for other in open_rows:
        oid = other["id"]
        if (
            oid != tid
            and (held := repo.get(c.db, oid)) is not None
            and held.branch
            and trees(c.db, oid, s) & own_trees
        ):
            return 3
    return 4


def valid_mark(mark: object) -> bool:
    """Return whether an expedite mark has the known string fields and kind."""
    return (
        isinstance(mark, dict)
        and all(isinstance(mark.get(field), str) for field in ("db", "kind", "id", "since"))
        and mark["kind"] in ("ticket", "change")
    )


_valid_mark = valid_mark  # old name (ADR-0025)


def in_tree(c: Candidate, mark: dict, s: dict) -> bool:
    """Return whether a valid expedite mark contains the candidate in current state."""
    if not valid_mark(mark) or mark["db"] != c.db:
        return False
    tid = c.issue["id"]
    if mark["kind"] == "ticket":
        return tid == mark["id"] or tid.startswith(mark["id"] + ".")
    record_key = f"{c.db}:openspec/changes/{mark['id']}"
    if c.spec_key == record_key:
        return True
    specs = s.get("specs", {})
    rec = specs.get(record_key) if isinstance(specs, dict) else None
    if not isinstance(rec, dict):
        return False
    tickets, epic = rec.get("tickets"), rec.get("epic")
    return (isinstance(tickets, dict) and tid in tickets) or (
        isinstance(epic, str) and bool(epic) and tid.startswith(epic + ".")
    )


def expedite_rank(c: Candidate, expedited: list[dict], s: dict) -> int:
    """Return the first containing mark's index, or the length of the marks list."""
    if not isinstance(expedited, list):
        expedited = []
    return next((i for i, mark in enumerate(expedited) if in_tree(c, mark, s)), len(expedited))


HOLD_EXEMPT_KINDS = ("review", "answer", "rank")


def held_kind(c: Candidate) -> bool:
    """Return True when the WIP limit holds a candidate of this kind (REQ-553)."""
    return c.kind not in HOLD_EXEMPT_KINDS


def order(
    rows: list[Candidate],
    s: dict,
    open_rows: list[dict],
    expedited: list[dict],
    free: Callable[[], int],
) -> list[Candidate]:
    """Return a new list ordered by expedite rank, stage, then position in bd ready.

    Of the non-expedited stage-4 rows only the first free() stay, in their sorted order; free is
    called at most once and only when such a row exists.
    """
    if not isinstance(expedited, list):
        expedited = []
    unmarked = len(expedited)
    staged = sorted(
        ((expedite_rank(c, expedited, s), stage(c, s, open_rows), c) for c in rows),
        key=lambda p: (p[0], p[1], p[2].index),
    )
    if any(rank == unmarked and n == 4 and held_kind(c) for rank, n, c in staged):
        room = free()
        kept: list[tuple[int, int, Candidate]] = []
        for p in staged:
            if p[0] == unmarked and p[1] == 4 and held_kind(p[2]):
                if room <= 0:
                    continue
                room -= 1
            kept.append(p)
        staged = kept
    return [c for _, _, c in staged]


def prune(
    expedited: list[dict],
    open_by_db: dict[str, list[dict]],
    specs: dict,
    folder_exists: Callable[[str, str], bool],
) -> tuple[list[dict], list[dict]]:
    """Return new kept and removed lists for finished or invalid expedite marks."""
    if not isinstance(expedited, list):
        return [], [expedited]
    kept: list[dict] = []
    removed: list[dict] = []
    for mark in expedited:
        if not valid_mark(mark):
            removed.append(mark)
            continue
        db, mid = mark["db"], mark["id"]
        if mark["kind"] == "ticket":
            drop = db in open_by_db and mid not in [r["id"] for r in open_by_db[db]]
        else:
            rec = specs.get(f"{db}:openspec/changes/{mid}")
            drop = bool(rec.get("done")) if isinstance(rec, dict) else not folder_exists(db, mid)
        (removed if drop else kept).append(mark)
    return kept, removed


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


def one_line(text: object, n: int = 80) -> str:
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


class Wip(NamedTuple):
    """Sorted key lists of the work that counts toward, or is exempt from, `wip_limit`."""

    review: list[str]
    queued: list[str]
    merging: list[str]
    running_new: list[str]


def wip_count(
    open_by_db: dict[str, list[dict]],
    runs: dict[str, dict],
    has: Callable[[str, dict, str], bool],
) -> Wip:
    """Return `Wip(review, queued, merging, running_new)` (REQ-576).

    `review` holds the `awaiting-review` tickets, `merging` the `ready-to-merge` tickets that
    the `merging` field of a running merge job's `runs` entry names, `queued` the other
    `ready-to-merge` tickets and `running_new` the tickets of a running new-work job (`new` is
    True) not already counted.
    The WIP count is `review + queued + running_new`.
    """
    named = {
        key(e["db"], e["merging"])
        for e in runs.values()
        if isinstance(e, dict)
        and e.get("kind") == "merge"
        and isinstance(e.get("db"), str)
        and isinstance(e.get("merging"), str)
    }
    review: list[str] = []
    queued: list[str] = []
    merging: list[str] = []
    for db, rows in open_by_db.items():
        for x in rows:
            k = key(db, x["id"])
            if has(db, x, "awaiting-review"):
                review.append(k)
            elif has(db, x, "ready-to-merge"):
                (merging if k in named else queued).append(k)
    seen = set(review) | set(queued) | set(merging)
    running = {
        key(e["db"], e["tid"])
        for e in runs.values()
        if isinstance(e, dict)
        and e.get("kind") == "ticket"
        and e.get("new") is True
        and isinstance(e.get("db"), str)
        and isinstance(e.get("tid"), str)
    }
    return Wip(sorted(review), sorted(queued), sorted(merging), sorted(running - seen))
