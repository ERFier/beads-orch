"""Flag propagation: the `flag-propagation` subscriber and the per-pass worker (ADR-0145).

The subscriber records one request per target ticket in the `carries` section of `state.json`;
`apply` runs once per pass for every repo after the spec sync and before dispatch, gathers the
rows, asks `services.propagation.carry` and writes the result. The policy stays in the service;
this module only gathers rows and writes. The release flag is copied once (REQ-671).
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Iterable

from ..adapters.beads.bd import (
    RELEASE_AFTER_KEY,
    issue,
    metadata_support,
    read_back_metadata,
    set_metadata,
    set_priority,
    show_many,
)
from ..core.candidates import id_ok
from ..core.events import Event
from ..core.units import MiniChangeRecord, UnitKind, UnitRef
from ..platform import hooks, statelock
from ..platform.config import all_dbs, key
from ..platform.util import change_name_of, log, utc_z
from ..ports.units import ChangeUnit
from ..services import propagation as policy
from ..store import state
from ..store.changes import changes as change_repo

SECTION = "carries"
_MERGE_ROLES = (policy.ARCHIVE, policy.TEST_DEBT, policy.RESOLUTION)


def _id_ok(x: object) -> bool:
    return bool(id_ok(x))


def _ids(raw: object) -> list[str]:
    """The comma-separated ids of an event field, without blanks."""
    if not isinstance(raw, str):
        return []
    return [p.strip() for p in raw.split(",") if p.strip()]


def _record(db: str, ticket: str, role: str, parent: str | None, sources: list[str]) -> dict:
    return {
        "db": db,
        "ticket": ticket,
        "role": role,
        "parent": parent,
        "sources": sources,
        "at": utc_z(),
    }


def _request(db: str, ticket: str, role: str, parent: str | None, sources: list[str]) -> bool:
    """Write the request `<db>:<ticket>` once; an existing one stays as it is."""
    k = key(db, ticket)
    written = [False]

    def apply_(doc: dict) -> dict:
        section = doc.get(SECTION)
        if not isinstance(section, dict):
            section = doc[SECTION] = {}
        if k not in section:
            section[k] = _record(db, ticket, role, parent, sources)
            written[0] = True
        return doc

    statelock._rewrite_state(apply_, "flag-propagation")
    return written[0]


def on_event(event: Event) -> None:
    """Event-bus subscriber `flag-propagation`: one request per target ticket (REQ-668)."""
    db = event.unit.db
    data = event.data
    if event.NAME == "UnitCreated":
        role = data.get("role")
        parent_ref = getattr(event, "parent", None)
        parent = parent_ref.key if parent_ref is not None else None
        targets = [(data.get("ticket"), role, parent)]
        sources = _ids(data.get("sources"))
    elif event.NAME == "ChangePlanned":
        parent = data.get("epic")
        targets = [(t, policy.PLANNED, parent) for t in _ids(data.get("tickets"))]
        sources = []
    else:
        return
    for ticket, role, parent in targets:
        ok = _id_ok(db) and _id_ok(parent or "x") and all(_id_ok(x) for x in sources)
        if (
            not ok
            or not isinstance(ticket, str)
            or not _id_ok(ticket)
            or not isinstance(role, str)
            or not role
        ):
            log(f"flags: dropped a malformed request for {ticket!r} in {db!r}")
            continue
        _request(db, ticket, role, parent if isinstance(parent, str) else None, sources)


def _read(db: str, tid: str | None) -> dict | None:
    """The row of `tid`, None when there is none to read."""
    if not tid:
        return None
    row = issue(db, tid)
    return row if isinstance(row, dict) else None


def _change_of(s: dict, db: str, epic: str | None) -> ChangeUnit | None:
    """The change record of `db` whose epic is `epic`, or None."""
    if not epic:
        return None
    return next((r for r in change_repo(s).changes(db) if r.epic == epic), None)


def merge_parent(
    db: str,
    rec: ChangeUnit,
    name: str | None,
    s: dict | None,
    *,
    tolerant: bool = False,
    reader: Callable[[str, str], object] | None = None,
) -> policy.Parent:
    """The merge facts of the change `rec` as a `Parent`: the one gathering of sites and worker.

    `tolerant`: a ticket that cannot be read counts as having no priority (creation sites);
    the worker lets the error through so the request is retried. `reader` is the caller's
    `issue` (a site reads through its own module); the worker uses this module's.
    """
    from .gitops import change_expedited  # inside: gitops imports app

    epic = rec.epic or None
    ids = [str(t) for t in rec.tickets if t != epic]
    rows: dict[str, dict] = {}
    safe = list(dict.fromkeys(i for i in [epic, *ids] if i and id_ok(i)))
    if reader is None and ids and safe:
        # one `bd show` for all members instead of one per member (REQ-569 call volume)
        try:
            for r in show_many(db, safe, check=False):
                if isinstance(r, dict) and isinstance(r.get("id"), str):
                    rows[r["id"]] = r
        except Exception:  # noqa: BLE001 - fall back to the single reads below
            rows = {}

    def read(tid: str | None) -> dict | None:
        try:
            if reader is None and tid in rows:
                return rows[tid]
            if reader is None or not tid:
                return _read(db, tid)
            row = reader(db, tid)
            return row if isinstance(row, dict) else None
        except Exception:  # noqa: BLE001 - a creation site never fails on a priority read
            if tolerant:
                return None
            raise

    prios = [(read(t) or {}).get("priority") for t in ids]
    marks = s.get("expedited") if s is not None else None
    facts = ((read(epic) or {}).get("priority"), prios, change_expedited(marks, db, name, epic))
    return policy.Parent(epic, None, facts)


def source_of(row: dict | None, tid: str) -> policy.Source:
    """The policy view of a source row (priority and release flag, raw)."""
    r = row or {}
    # real bd stores a bare `true` as the JSON boolean; the policy counts the string "true"
    flag = "true" if state.flagged(r) else None
    return policy.Source(tid, r.get("priority"), flag)


def first_priority(
    role: str,
    parent: policy.Parent,
    sources: list[policy.Source] | tuple = (),
    s: dict | None = None,
    *,
    db: str = "",
) -> int:
    """The priority a unit created in `role` gets at creation (what `carry` answers)."""
    marks = (s.get("expedited") if s is not None else None) or ()
    prio = policy.carry(role, parent, list(sources), marks, db=db).priority
    return policy.DEFAULT_PRIORITY if prio is None else prio


def publish_created(
    site: str,
    db: str,
    ticket: str,
    role: str,
    parent: str | None = None,
    sources: Iterable[object] = (),
) -> None:
    """Publish `UnitCreated` of `ticket`; a failure is logged and never fails the creation."""
    try:
        from ..core.events import UnitCreated
        from . import events  # inside: events imports this module

        if not _id_ok(ticket):
            return
        ids = ",".join(x for x in sources if isinstance(x, str) and _id_ok(x))
        unit = UnitRef(UnitKind.TICKET, db, ticket)
        pref = UnitRef(UnitKind.TICKET, db, parent) if parent and _id_ok(parent) else None
        data = {"ticket": ticket, "role": role, "sources": ids}
        events.publish(UnitCreated(unit, 0, utc_z(), parent=pref, data=data))
    except Exception as ex:  # noqa: BLE001 - the unit exists; never fail the creation
        log(f"{site}: UnitCreated not published: {type(ex).__name__}")


def publish_planned(
    site: str, db: str, name: str, epic: str | None, tickets: Iterable[object]
) -> None:
    """Publish `ChangePlanned` of change `name` for newly recorded `tickets` (none: nothing)."""
    try:
        from ..core.events import ChangePlanned
        from . import events  # inside: events imports this module

        ids = [x for x in tickets if isinstance(x, str) and _id_ok(x)]
        if not ids or not isinstance(epic, str) or not _id_ok(epic):
            return
        unit = UnitRef(UnitKind.CHANGE, db, name)
        data = {"epic": epic, "tickets": ",".join(ids)}
        events.publish(ChangePlanned(unit, 0, utc_z(), data=data))
    except Exception as ex:  # noqa: BLE001 - the plan is recorded; never fail it
        log(f"{site}: ChangePlanned not published: {type(ex).__name__}")


def _insert_mark(s: dict, db: str, ticket: str, candidate: str) -> None:
    """Mark `ticket` right before the mark of `candidate` in this pass's state (REQ-670)."""
    marks = s.get("expedited")
    if not isinstance(marks, list):
        return
    at = next(
        (
            i
            for i, m in enumerate(marks)
            if isinstance(m, dict)
            and (m.get("db"), m.get("kind"), m.get("id")) == (db, "ticket", candidate)
        ),
        None,
    )
    if at is None:
        return
    mark = {"db": db, "kind": "ticket", "id": ticket, "since": utc_z()}
    s["expedited"] = [*marks[:at], mark, *marks[at:]]
    log(f"expedite: {candidate} -> change {ticket}")


def _carry_release(db: str, ticket: str, source: str) -> None:
    """Copy the release flag once (REQ-671); a failed write keeps the request (raises)."""
    if not metadata_support(db):
        log(f"flags: {ticket} not carried: no issue metadata")
        return
    set_metadata(db, ticket, RELEASE_AFTER_KEY, "true")
    if not read_back_metadata(db, ticket, RELEASE_AFTER_KEY, "true"):
        raise RuntimeError("release flag did not read back")
    log(f"{ticket}: release flag carried over from {source}")


def _apply_one(s: dict, req: dict) -> bool:
    """Apply one request; True when it is done (the request is dropped unless standing)."""
    db, ticket, role = req["db"], req["ticket"], req["role"]
    parent = req.get("parent")
    row = _read(db, ticket)
    if row is None or row.get("status") == "closed":
        return True
    parent_row = _read(db, parent) if role not in _MERGE_ROLES else None
    sources = [source_of(_read(db, i), i) for i in req.get("sources", [])]
    rec = _change_of(s, db, parent) if role in _MERGE_ROLES else None
    if rec is not None:
        name = change_name_of(rec.ref.key) if rec.ref.kind is UnitKind.CHANGE else None
        pr = merge_parent(db, rec, name, s)
    else:
        pr = policy.Parent(parent, (parent_row or {}).get("priority"), None)
    result = policy.carry(role, pr, sources, s.get("expedited") or (), db=db, target=ticket)
    new = policy.raised(row.get("priority"), result.priority)
    if new is not None:
        set_priority(db, ticket, new)
        log(f"{ticket}: priority {row.get('priority')} -> {new} (from {parent})")
    if result.expedite:
        _insert_mark(s, db, ticket, result.expedite)
    if result.release:
        _carry_release(db, ticket, result.release)
    return not result.standing


def _why(ex: Exception) -> str:
    return "bd failed" if isinstance(ex, subprocess.CalledProcessError) else type(ex).__name__


def _valid_request(k: str, req: object) -> dict | None:
    if not isinstance(req, dict):
        log(f"flags: dropped a malformed request {k!r}")
        return None
    parent, sources = req.get("parent"), req.get("sources", [])
    ok = (
        _id_ok(req.get("db"))
        and _id_ok(req.get("ticket"))
        and isinstance(req.get("role"), str)
        and (parent is None or _id_ok(parent))
        and isinstance(sources, list)
        and all(_id_ok(x) for x in sources)
        and k == key(req["db"], req["ticket"])
    )
    if not ok:
        log(f"flags: dropped a malformed request {k!r}")
        return None
    return req


def _migrate(s: dict) -> None:
    """Add a standing request for each open recorded archive or resolution ticket (ADR-0145)."""
    section = s.get(SECTION)
    have = section if isinstance(section, dict) else {}
    for rec in change_repo(s).changes():
        archive = None if isinstance(rec, MiniChangeRecord) else rec.archive
        found = [
            (policy.ARCHIVE, archive.ticket if archive is not None else None),
            (policy.RESOLUTION, rec.resolution.ticket if rec.resolution else None),
        ]
        for role, tid in found:
            if not tid or key(rec.ref.db, tid) in have or not _id_ok(tid):
                continue
            try:
                row = _read(rec.ref.db, tid)
            except Exception as ex:  # noqa: BLE001 - a lookup failure retries next pass
                log(f"flags: {tid} not migrated: {_why(ex)}; retried next pass")
                continue
            if row is None or row.get("status") == "closed":
                continue
            s.setdefault(SECTION, {})
            if not isinstance(s[SECTION], dict):
                s[SECTION] = {}
            s[SECTION][key(rec.ref.db, tid)] = _record(rec.ref.db, tid, role, rec.epic, [])
            have = s[SECTION]


def apply(s: dict) -> None:
    """Apply the requests of this pass; a failed request is logged and kept (REQ-668)."""
    state.save_state(s)  # adopt the requests the subscriber wrote
    try:
        _migrate(s)
    except Exception as ex:  # noqa: BLE001 - the migration never stops the pass
        log(f"flags: migration failed: {type(ex).__name__}")
    section = s.get(SECTION)
    if not isinstance(section, dict):
        return
    known = set(all_dbs())
    for k, raw in list(section.items()):
        req = _valid_request(k, raw)
        if req is None:
            del section[k]
            continue
        if known and req["db"] not in known:
            continue
        try:
            done = _apply_one(s, req)
        except Exception as ex:  # noqa: BLE001 - a failure keeps the request, never stops the loop
            log(f"flags: {req['ticket']} not carried: {_why(ex)}; retried next pass")
            continue
        if done:
            del section[k]
    state.save_state(s)


hooks.register_feature(
    hooks.Feature(
        "flag-propagation",
        "0.59.0",
        keys=(),
        default_on=True,
        docs="docs/guide/how/flag-propagation.md",
        summary="a created unit takes over its parent's priority, expedite mark and release flag",
    ),
    module=__name__,
)
