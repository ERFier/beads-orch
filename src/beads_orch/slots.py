"""Work limits: the units that each end in their own merge into the base branch (REQ-571).

A repo with `[repos.<db>.pipeline]` has a limit `max_changes` on its units: each planned change
in `in_flight`, each open bug batch that holds a slot, each open mini change (`replan`). Pure
functions over the state; `bd` is read only where the caller asks for it (`read_tickets`).
Stdlib plus `config`, `beads`, `flow` and `util`; never `gitops`, `pipeline` or `candidates`.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TypeGuard

from .beads import issue, open_issues
from .config import C
from .flow import check_change_name, one_line, valid_mark
from .util import bug_batch_of, change_name_of, log, parse_time, replan_of

IN_FLIGHT_MAX = 20

_ID_OK = re.compile(r"[A-Za-z0-9_./:\[\]-]{1,200}")  # same shape as gitops._ID_OK


@dataclass(frozen=True)
class Unit:
    key: str
    name: str
    kind: str  # "change" | "bugs" | "replan"
    plan: str | None
    waiting: bool
    since: str | None
    priority: int = 2


def _id_or_none(v: object) -> str | None:
    if isinstance(v, str) and _ID_OK.fullmatch(v) and not v.startswith("-"):
        return v
    return None


def in_flight_of(v: object, db: str) -> list[dict]:
    """The valid `in_flight` entries of a pipeline state entry (the last IN_FLIGHT_MAX)."""
    out = []
    for x in v if isinstance(v, list) else []:
        if not isinstance(x, dict):
            continue
        if not {"name", "key", "change_ticket", "plan", "run"} <= x.keys():
            continue
        name, key, run = x.get("name"), x.get("key"), x.get("run")
        plan = _id_or_none(x.get("plan"))
        change_ticket = _id_or_none(x.get("change_ticket"))
        if not isinstance(name, str) or not isinstance(key, str) or not key.startswith(f"{db}:"):
            continue
        if plan is None or (x["change_ticket"] is not None and change_ticket is None):
            continue
        if not isinstance(run, str) or not re.fullmatch(r"[0-9a-f]{12}", run):
            continue
        try:
            check_change_name(name)
        except ValueError:
            continue
        out.append(
            {"name": name, "key": key, "change_ticket": change_ticket, "plan": plan, "run": run}
        )
    return out[-IN_FLIGHT_MAX:]


def limit(db: str) -> int | None:
    """`max_changes` of the repo's pipeline; None when the repo has no pipeline."""
    pipes = getattr(C, "pipelines", {})
    if db not in pipes:
        return None
    return pipes[db].get("max_changes", 1)


def _closed(db: str, tid: object) -> bool:
    tid = _id_or_none(tid)
    if tid is None:
        return False
    try:
        return (issue(db, tid) or {}).get("status") == "closed"
    except Exception as e:  # noqa: BLE001 - a bd failure keeps the unit
        log(f"{db}:{tid}: status unreadable: {type(e).__name__}: {one_line(str(e), 200)}")
        return False


def _records(s: dict, db: str, *, read_tickets: bool) -> list[tuple[str, dict]]:
    """Open `bugs` and `replan` records of `db`, by key."""
    specs = s.get("specs") if isinstance(s, dict) else None
    out: list[tuple[str, dict]] = []
    if not isinstance(specs, dict):
        return out
    for key in sorted(k for k in specs if isinstance(k, str)):
        rec = specs[key]
        if not key.startswith(f"{db}:") or not isinstance(rec, dict):
            continue
        fmt = rec.get("format")
        if fmt not in ("bugs", "replan") or rec.get("done") is True:
            continue
        if (bug_batch_of(key) if fmt == "bugs" else replan_of(key)) is None:
            continue
        if _id_or_none(rec.get("epic")) is None:
            continue
        if read_tickets and _closed(db, rec.get("epic")):
            continue
        out.append((key, rec))
    return out


def _since(rec: dict) -> str | None:
    v = rec.get("slot_since")
    return v if isinstance(v, str) else None


def _merged(s: dict, key: str) -> bool:
    """The change's spec record is done: its merge freed the slot, the entry is pruned later."""
    specs = s.get("specs") if isinstance(s, dict) else None
    rec = specs.get(key) if isinstance(specs, dict) else None
    return isinstance(rec, dict) and rec.get("done") is True


def units(s: dict, db: str, *, read_tickets: bool = False) -> list[Unit]:
    """Planned changes in `in_flight` order, then holding records by key."""
    pipe = s.get("pipeline") if isinstance(s, dict) else None
    entry = pipe.get(db) if isinstance(pipe, dict) else None
    flight = in_flight_of(entry.get("in_flight") if isinstance(entry, dict) else None, db)
    out = [
        Unit(i["key"], i["name"], "change", i["plan"], False, None)
        for i in flight
        if not _merged(s, i["key"])
        and not (
            read_tickets and i["change_ticket"] is not None and _closed(db, i["change_ticket"])
        )
    ]
    for key, rec in _records(s, db, read_tickets=read_tickets):
        if rec["format"] == "bugs" and rec.get("slot") == "waiting":
            continue
        kind = "bugs" if rec["format"] == "bugs" else "replan"
        out.append(Unit(key, change_name_of(key), kind, None, False, None))
    return out


def slot_wait_of(v: object) -> dict | None:
    """A valid `slot_wait` of a pipeline entry: priority int 0-4 and a time; else None."""
    if not isinstance(v, dict):
        return None
    p, since = v.get("priority"), v.get("since")
    if not _usable_priority(p) or not isinstance(since, str) or parse_time(since) is None:
        return None
    return {"priority": p, "since": since}


def _entry_of(s: dict, db: str) -> dict:
    pipe = s.get("pipeline") if isinstance(s, dict) else None
    entry = pipe.get(db) if isinstance(pipe, dict) else None
    return entry if isinstance(entry, dict) else {}


def plan_name(entry: dict) -> str | None:
    """The normalised change name that the entry's `plan` step would plan, if valid."""
    proposal = entry.get("proposal")
    raw = proposal.get("change") if isinstance(proposal, dict) else None
    if not isinstance(raw, str):
        return None
    try:
        return check_change_name(change_name_of(raw))
    except ValueError:
        return None


def _plan_unit(s: dict, db: str) -> Unit | None:
    """The `plan` step of the pipeline entry that waits for a slot."""
    entry = _entry_of(s, db)
    sw = slot_wait_of(entry.get("slot_wait"))
    name = plan_name(entry)
    if sw is None or name is None:
        return None
    return Unit(f"{db}:{name}", name, "change", None, True, sw["since"], sw["priority"])


def _marked(s: dict, db: str, name: str, epic: str, members: list[str]) -> bool:
    """An expedite mark covers the batch's change name, its epic or a member (ticket tree)."""
    marks = s.get("expedited") if isinstance(s, dict) else None
    for m in marks if isinstance(marks, list) else []:
        if not valid_mark(m) or m["db"] != db:
            continue
        if m["kind"] == "change" and m["id"] == name:
            return True
        if m["kind"] == "ticket" and any(
            t == m["id"] or t.startswith(m["id"] + ".") for t in [epic, *members]
        ):
            return True
    return False


def ticket_marked(s: dict, db: str, ids: Iterable[str]) -> bool:
    """A valid ticket mark of `db` covers one of `ids` (its tree)."""
    marks = s.get("expedited") if isinstance(s, dict) else None
    ids = list(ids)
    return any(
        valid_mark(m)
        and m["db"] == db
        and m["kind"] == "ticket"
        and any(t == m["id"] or t.startswith(m["id"] + ".") for t in ids)
        for m in (marks if isinstance(marks, list) else [])
    )


def _record_ids(rec: dict) -> list[str]:
    epic = _id_or_none(rec.get("epic"))
    tickets = rec.get("tickets")
    ids = [t for t in (tickets if isinstance(tickets, dict | list) else []) if isinstance(t, str)]
    return ([epic] if epic else []) + ids


def _bug_priority(s: dict, db: str, key: str, rec: dict, by_id: dict[str, object]) -> int:
    epic = _id_or_none(rec.get("epic")) or ""
    tickets = rec.get("tickets")
    members = [
        t for t in (tickets if isinstance(tickets, dict | list) else []) if isinstance(t, str)
    ]
    members = [t for t in members if t != epic]
    prios = [by_id.get(t) for t in members]
    name = change_name_of(key)
    return change_merge_priority(by_id.get(epic), prios, _marked(s, db, name, epic, members))


def waiting(s: dict, db: str, rows: list[dict] | None = None) -> list[Unit]:
    """The bug batches waiting for a slot, and the `plan` step that waits for one."""
    recs = [
        (key, rec)
        for key, rec in _records(s, db, read_tickets=False)
        if rec["format"] == "bugs" and rec.get("slot") == "waiting"
    ]
    by_id: dict[str, object] = {}
    if recs:
        try:
            got = rows if rows is not None else open_issues(db)
        except Exception as e:  # noqa: BLE001 - a bd failure leaves the default priority
            log(f"{db}: priorities unreadable: {type(e).__name__}: {one_line(str(e), 200)}")
            got = []
        by_id = {str(x["id"]): x.get("priority") for x in got if isinstance(x, dict) and "id" in x}
    out = [
        Unit(
            key,
            change_name_of(key),
            "bugs",
            None,
            True,
            _since(rec),
            _bug_priority(s, db, key, rec, by_id),
        )
        for key, rec in recs
    ]
    plan = _plan_unit(s, db)
    return out + ([plan] if plan else [])


def _rank_key(priority: int, since: str | None, key: str) -> tuple[int, int, datetime, str]:
    t = parse_time(since)
    if t is None:
        return (priority, 1, datetime.max.replace(tzinfo=UTC), key)
    return (priority, 0, t, key)


def _rank(u: Unit) -> tuple[int, int, datetime, str]:
    return _rank_key(u.priority, u.since, u.key)


def count(s: dict, db: str, *, read_tickets: bool = False) -> int:
    return len(units(s, db, read_tickets=read_tickets))


def _usable_priority(p: object) -> TypeGuard[int]:
    return isinstance(p, int) and not isinstance(p, bool) and 0 <= p <= 4


def change_merge_priority(
    epic_prio: object, ticket_prios: Iterable[object], expedited: bool
) -> int:
    """Priority of a ticket that holds up a change merge (beads-orch-hfyu).

    The epic's priority, or the highest one (lowest number) among the change's tickets when that
    is higher; 0 while the change is expedited. Values that are not ints 0-4 are ignored; 2 when
    none is usable.
    """
    known = [p for p in [epic_prio, *ticket_prios] if _usable_priority(p)]
    if expedited:
        return 0
    return min(known) if known else 2


def may_plan(
    s: dict,
    db: str,
    priority: int,
    since: str,
    expedited: bool,
    *,
    key: str = "",
    rows: list[dict] | None = None,
) -> bool:
    """Whether the waiting `plan` step takes a slot now (REQ-572, REQ-575)."""
    if expedited:
        return True
    lim = limit(db)
    if lim is None:
        return True
    if count(s, db) >= lim:
        return False
    mine = _rank_key(priority, since, key)
    return not any(_rank(u) < mine for u in waiting(s, db, rows) if u.key != key)


def grant(s: dict, db: str, now: datetime, rows: list[dict] | None = None) -> None:
    """Give free slots to the waiting bug batches that rank first; stop at a waiting plan step."""
    lim = limit(db)
    if lim is None:
        return
    try:
        n = count(s, db)
        for key, rec in _records(s, db, read_tickets=False):
            if (
                rec["format"] == "bugs"
                and rec.get("slot") == "waiting"
                and ticket_marked(s, db, _record_ids(rec))
            ):
                rec.pop("slot", None)
                rec.pop("slot_since", None)
                n += 1
                log(f"{key.split(':', 1)[1]}: change slot granted ({n} of {lim})")
        while n < lim:
            queue = sorted(waiting(s, db, rows), key=_rank)
            if not queue or queue[0].kind != "bugs":
                return
            first = queue[0]
            rec = s["specs"][first.key]
            rec.pop("slot", None)
            rec.pop("slot_since", None)
            n += 1
            log(f"{first.key.split(':', 1)[1]}: change slot granted ({n} of {lim})")
    except Exception as e:  # noqa: BLE001 - a grant must never stop the pass
        log(f"{db}: slot grant failed: {type(e).__name__}: {one_line(str(e), 200)}")
