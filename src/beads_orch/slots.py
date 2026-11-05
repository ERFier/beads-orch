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
from typing import TypeGuard

from .beads import issue
from .config import C
from .flow import check_change_name, one_line
from .util import bug_batch_of, change_name_of, log, replan_of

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
    if db not in C.pipelines:
        return None
    return C.pipelines[db].get("max_changes", 1)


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


def units(s: dict, db: str, *, read_tickets: bool = False) -> list[Unit]:
    """Planned changes in `in_flight` order, then holding records by key."""
    pipe = s.get("pipeline") if isinstance(s, dict) else None
    entry = pipe.get(db) if isinstance(pipe, dict) else None
    flight = in_flight_of(entry.get("in_flight") if isinstance(entry, dict) else None, db)
    out = [
        Unit(i["key"], i["name"], "change", i["plan"], False, None)
        for i in flight
        if not (read_tickets and i["change_ticket"] is not None and _closed(db, i["change_ticket"]))
    ]
    for key, rec in _records(s, db, read_tickets=read_tickets):
        if rec["format"] == "bugs" and rec.get("slot") == "waiting":
            continue
        kind = "bugs" if rec["format"] == "bugs" else "replan"
        out.append(Unit(key, change_name_of(key), kind, None, False, None))
    return out


def waiting(s: dict, db: str) -> list[Unit]:
    """The bug batches waiting for a slot."""
    return [
        Unit(key, change_name_of(key), "bugs", None, True, _since(rec))
        for key, rec in _records(s, db, read_tickets=False)
        if rec["format"] == "bugs" and rec.get("slot") == "waiting"
    ]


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
