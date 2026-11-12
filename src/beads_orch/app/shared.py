"""Adopt and migrate the shared ticket records in Beads (ADR-0081).

The record format and its writer are `store.shared` (legacy-dissolution P2-6).
"""

from __future__ import annotations

from ..adapters.beads import bd as beads
from ..platform.util import log, utc_z
from ..store import shared as store_shared
from ..store.shared import (
    _COUNTERS,
    _branch_ok,
    _is_int,
    _last_written,
    _logged,
    _retry,
    _unsupported,
    parse,
    write,
)


def _set_metadata(db: str, tid: str, key: str, value: str) -> None:
    beads.set_metadata(db, tid, key, value)  # looked up per call, so a patched setter is used


# The store's shared-record writer reaches Beads through this binding (store.shared).
store_shared.bind_metadata_writer(_set_metadata)


def migrate(s: dict) -> None:
    """Write the record of each open or hold-labelled closed ticket without one (Decision 7).

    Per database without `beads_migrated[<db>]`; the marker is set only when every write
    succeeded, so a failed write is retried at the next start. `state.json` keeps its records.
    """
    from ..adapters.beads import bd as beads
    from ..platform.config import all_dbs

    if not isinstance(s.get("tickets"), dict):
        return
    from ..store.tickets import tickets

    repo = tickets(s)
    held = {f"{r.ref.db}:{r.ref.key}" for r in repo.tickets()}
    done = s.get("beads_migrated")
    if not isinstance(done, dict):
        done = s["beads_migrated"] = {}
    try:
        dbs = all_dbs()
    except Exception as error:  # noqa: BLE001 - a missing workspace never stops the loop
        log(f"state: migration skipped: {error}")
        return
    for db in dbs:
        if db in done:
            continue
        rows: list = []
        if any(k.startswith(f"{db}:") for k in held):
            try:
                rows = beads.open_issues(db) + beads.closed_with_labels(
                    db, sorted(beads.HOLD_LABELS)
                )
            except Exception as error:  # noqa: BLE001 - a failing bd read never stops the loop
                log(f"state: migration of {db} skipped: {error}")
                continue
        todo = []
        for row in rows:
            tid = row.get("id") if isinstance(row, dict) else None
            k = f"{db}:{tid}"
            if isinstance(tid, str) and k in held and parse(row) is None:
                todo.append(k)
        write(todo, s)
        if any(k in _retry or k not in _last_written for k in todo) or db in _unsupported:
            continue
        done[db] = utc_z()
        log(f"state: {len(todo)} ticket records of {db} written to Beads")


def adopt(s: dict, db: str, row: dict) -> None:
    """Merge the row's valid `orch` record into the local ticket record (Decision 3)."""
    record = parse(row)
    tid = row.get("id") if isinstance(row, dict) else None
    if not record or not isinstance(tid, str) or not tid:
        return
    from ..store.tickets import tickets

    repo = tickets(s)
    before = repo.get(db, tid)
    fresh = before is None or not before.history
    rec = repo.ticket(db, tid)
    k = f"{db}:{tid}"
    changes: dict = {}
    for f in _COUNTERS:
        if f not in record:
            continue
        local = getattr(rec, f)
        local = local if _is_int(local) else 0
        if record[f] > local:
            changes[f] = record[f]
        elif record[f] < local and (k, f) not in _logged:
            _logged.add((k, f))
            log(f"state: {tid} {f} in Beads ({record[f]}) below local ({local}); kept {local}")
    name = record.get("branch")
    if isinstance(name, str) and name != rec.branch:
        if rec.branch is None and _branch_ok(db, tid, name):
            changes["branch"] = name
        else:
            from ..core.text import one_line

            log(f"state: {tid} branch {one_line(name, 80)!r} in Beads ignored")
    if fresh:
        for f in ("history", "findings", "sent_back"):
            if f in record:
                changes[f] = (
                    {"tree": record[f]["tree"], "base": record[f]["base"]}
                    if f == "sent_back"
                    else record[f]
                )
    from ..store.tickets import _thaw

    changes = {f: v for f, v in changes.items() if _thaw(getattr(rec, f)) != v}
    if changes:
        repo.put(rec.evolve(**changes))
