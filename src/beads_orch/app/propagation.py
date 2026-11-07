"""Flag propagation: the `flag-propagation` subscriber and the per-pass worker (ADR-0145).

The subscriber records one request per target ticket in the `carries` section of `state.json`;
`apply` runs once per pass for every repo after the spec sync and before dispatch, gathers the
rows, asks `services.propagation.carry` and writes the result. The policy stays in the service;
this module only gathers rows and writes. Expedite and release parts are added by later tickets
(see `_apply_one`).
"""

from __future__ import annotations

import subprocess

from .. import state
from ..beads import issue, set_priority
from ..config import all_dbs, key
from ..core.events import Event
from ..core.units import MiniChangeRecord, UnitKind
from ..ports.units import ChangeUnit
from ..services import propagation as policy
from ..store.changes import changes as change_repo
from ..util import change_name_of, log, utc_z

SECTION = "carries"
_MERGE_ROLES = (policy.ARCHIVE, policy.TEST_DEBT, policy.RESOLUTION)


def _id_ok(x: object) -> bool:
    from ..candidates import id_ok  # inside: candidates imports app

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

    state._rewrite_state(apply_, "flag-propagation")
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
        if _request(db, ticket, role, parent if isinstance(parent, str) else None, sources):
            log(f"flags: {ticket} requested ({role})")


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


def _merge_facts(s: dict, db: str, parent: str | None) -> tuple | None:
    """`(epic priority, ticket priorities, expedited)` of the change whose epic is `parent`."""
    from ..gitops import change_expedited  # inside: gitops imports app

    rec = _change_of(s, db, parent)
    if rec is None:
        return None
    epic_row = _read(db, rec.epic)
    ids = [str(t) for t in rec.tickets if t != rec.epic]
    prios = [(_read(db, t) or {}).get("priority") for t in ids]
    name = change_name_of(rec.ref.key) if rec.ref.kind is UnitKind.CHANGE else None
    marks = s.get("expedited")
    return (
        (epic_row or {}).get("priority"),
        prios,
        change_expedited(marks, db, name, rec.epic),
    )


def _apply_one(s: dict, req: dict) -> bool:
    """Apply one request; True when it is done (the request is dropped unless standing)."""
    db, ticket, role = req["db"], req["ticket"], req["role"]
    parent = req.get("parent")
    row = _read(db, ticket)
    if row is None or row.get("status") == "closed":
        return True
    parent_row = _read(db, parent) if role not in _MERGE_ROLES else None
    sources = [
        policy.Source(
            i,
            (r or {}).get("priority"),
            ((r or {}).get("metadata") or {}).get("release_after_merge"),
        )
        for i in req.get("sources", [])
        for r in (_read(db, i),)
    ]
    merge = _merge_facts(s, db, parent) if role in _MERGE_ROLES else None
    pr = policy.Parent(parent, (parent_row or {}).get("priority"), merge)
    result = policy.carry(role, pr, sources, s.get("expedited") or (), db=db, target=ticket)
    new = policy.raised(row.get("priority"), result.priority)
    if new is not None:
        set_priority(db, ticket, new)
        log(f"{ticket}: priority {row.get('priority')} -> {new} (from {parent})")
    # Expedite mark and release flag (result.expedite, result.release) are added by later tickets.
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
            log(f"flags: {tid} requested ({role}, standing)")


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
