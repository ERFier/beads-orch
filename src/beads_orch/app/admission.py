"""The admission facts of one pass and the drain state (ADR-0138 Decisions 3, 7 and 8).

`facts` gathers what `services.admission.AdmissionManager` decides from: the pauses and holds,
the drain, the change slots of every repo with a pipeline and a lazy WIP count. It reads `bd`
only where the code it replaces does: the slot enumeration (with `read_tickets`) and the open
rows for the WIP count, and those only when a stage-4 ticket asks for room. A failing read is
logged and means "refuse new work, admit started work" for that pass. `loop` and the read model
call it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from ..adapters.beads.bd import has_label, issue, open_issues
from ..core import dispatch
from ..core.admission import StartRequest
from ..core.dispatch import check_change_name, valid_mark
from ..core.text import clean_reason, one_line
from ..core.units import (
    BugBatchRecord,
    MiniChangeRecord,
    PipelineRunRecord,
    ReleaseRunRecord,
    RunState,
    UnitKind,
)
from ..platform import hooks
from ..platform.config import C, all_dbs, key
from ..platform.util import bug_batch_of, change_name_of, log, parse_time, replan_of, utc_z
from ..services.admission import (
    AdmissionFacts,
    AdmissionManager,
    Drain,
    Pause,
    RepoSlots,
    SlotUnit,
    Wip,
    change_merge_priority,
    rank_key,
)
from ..store.changes import changes as change_repo
from ..store.runs import _ID_OK
from ..store.runs import runs as run_repo
from ..store.state import dispatch_pause, pause_entries, runs
from . import dispatch as app_dispatch

_MALFORMED: set[str] = set()
_LOGGED_FAILS: set[str] = set()


def manager() -> AdmissionManager:
    return AdmissionManager()


# ---------------------------------------------------------------- the drain state


def drain_entry(s: dict) -> dict | None:
    """The well-formed `drain` of the state (`by`, `since`, `reason`, maybe `complete`), else None.

    A malformed entry is logged once and treated as absent, as `dispatch_pause` is.
    """
    if not isinstance(s, dict) or "drain" not in s:
        return None
    raw = s["drain"]
    ok = (
        isinstance(raw, dict)
        and all(isinstance(raw.get(k), str) for k in ("by", "since", "reason"))
        and parse_time(raw["since"]) is not None
        and (raw.get("complete") is None or isinstance(raw["complete"], str))
    )
    if not ok:
        if "drain" not in _MALFORMED:
            _MALFORMED.add("drain")
            log("state: malformed drain; treated as absent")
        return None
    return dict(raw)


def set_drain(s: dict, by: str, reason: str, now: datetime | None = None) -> dict:
    """Write `s["drain"]`; the reason is cut to 200 characters without control characters."""
    t = now if now is not None else datetime.now().astimezone()
    entry = {"by": clean_reason(by)[:64], "since": utc_z(t), "reason": clean_reason(reason)}
    s["drain"] = entry
    _MALFORMED.discard("drain")
    return entry


def clear_drain(s: dict) -> bool:
    """Remove the drain; whether there was one."""
    _MALFORMED.discard("drain")
    return s.pop("drain", None) is not None


def _started_runs(s: dict) -> int:
    """Pipeline and release runs between their first and their last step."""
    n = 0
    repo = run_repo(s)
    for kind, section in (("pipeline", "pipeline"), ("release", "release_pipeline")):
        sec = s.get(section)
        for db in sorted(k for k in sec if isinstance(k, str)) if isinstance(sec, dict) else []:
            rec = repo.run(kind, db)  # type: ignore[arg-type]
            if rec.steps and rec.run_state is not RunState.DONE:
                n += 1
    return n


def _open_rows() -> dict[str, list[dict]]:
    return {d: open_issues(d) for d in all_dbs()}


def started_left(s: dict, facts: AdmissionFacts, rows: Mapping[str, list[dict]]) -> int:
    """The started units left of a drain, from the open rows of every repo; writes nothing."""
    left = sum(len(r.held) for r in facts.slots.values()) + _started_runs(s)
    for db, db_rows in rows.items():
        for x in db_rows:
            if has_label(db, x, "awaiting-review") or has_label(db, x, "ready-to-merge"):
                left += 1
                continue
            cand = dispatch.Candidate(db, x, "", "work", 0, None)
            if app_dispatch.stage(cand, s, db_rows) < 4:
                left += 1
    return left


def drain_progress(
    s: dict,
    facts: AdmissionFacts,
    jobs_running: int,
    *,
    open_by_db: Mapping[str, list[dict]] | None = None,
    now: datetime | None = None,
) -> int:
    """The started units left; write or clear `complete` in the drain entry (Decision 8).

    Started units: open tickets at stages 1-3 or labelled `awaiting-review` or `ready-to-merge`,
    units holding a change slot, and runs between their first and last step. With no drain set
    it returns 0 and writes nothing. A failing read counts as not complete (nothing is written).
    """
    entry = drain_entry(s)
    if entry is None or facts.drain is None:
        return 0
    try:
        rows = open_by_db if open_by_db is not None else _open_rows()
    except Exception as e:  # noqa: BLE001 - a bd failure never ends a drain
        log(f"drain: open tickets unreadable: {type(e).__name__}: {one_line(str(e), 200)}")
        return 1
    left = started_left(s, facts, rows)
    done = left == 0 and jobs_running == 0
    if done and entry.get("complete") is None:
        s["drain"] = {**entry, "complete": utc_z(now if now is not None else _now())}
        log("drain complete: nothing started remains")
    elif not done and entry.get("complete") is not None:
        s["drain"] = {k: v for k, v in entry.items() if k != "complete"}
        log("drain: started units again")
    return left


def _now() -> datetime:
    return datetime.now().astimezone()


# ---------------------------------------------------------------- the facts


def _pause_of(s: dict, now: datetime) -> Pause | None:
    dp = dispatch_pause(s, now)
    if dp is None or not dp["active"]:
        return None
    until = dp["until"]
    return Pause(dp["by"], utc_z(until) if until is not None else "unpause", dp["reason"])


# ---------------------------------------------------------------- the change slots
# The unit enumeration of the former `slots.py` (REQ-571); the rules are in the manager.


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


_Held = BugBatchRecord | MiniChangeRecord
RunRecord = PipelineRunRecord | ReleaseRunRecord


def _records(s: dict, db: str, *, read_tickets: bool) -> list[tuple[str, _Held]]:
    """Open bug-batch and mini-change records of `db`, by key."""
    out: list[tuple[str, _Held]] = []
    if not isinstance(s, dict):
        return out
    for rec in change_repo(s).changes(db):
        if not isinstance(rec, _Held) or rec.done:
            continue
        k = rec.key
        ok = bug_batch_of(k) if isinstance(rec, BugBatchRecord) else replan_of(k)
        if ok is None or _id_or_none(rec.epic) is None:
            continue
        if read_tickets and _closed(db, rec.epic):
            continue
        out.append((k, rec))
    return out


def _is_waiting(rec: _Held) -> bool:
    return isinstance(rec, BugBatchRecord) and rec.slot_waiting_since is not None


def _merged(s: dict, k: str) -> bool:
    """The change's spec record is done: its merge freed the slot, the entry is pruned later."""
    if not isinstance(s, dict):
        return False
    db, _, name = k.partition(":")
    rec = change_repo(s).get(db, name)
    return rec is not None and rec.done


def _run_of(s: dict, db: str) -> RunRecord:
    return run_repo(s if isinstance(s, dict) else {}).run("pipeline", db)


def units(
    s: dict, db: str, *, read_tickets: bool = False, run: RunRecord | None = None
) -> list[Unit]:
    """Planned changes in `in_flight` order, then holding records by key.

    `run` is the repo's change run record when the caller holds one that is not stored yet.
    """
    flight = (run if run is not None else _run_of(s, db)).in_flight
    out = [
        Unit(i.key, i.name, "change", i.plan, False, None)
        for i in flight
        if not _merged(s, i.key)
        and not (read_tickets and i.change_ticket is not None and _closed(db, i.change_ticket))
    ]
    for k, rec in _records(s, db, read_tickets=read_tickets):
        if _is_waiting(rec):
            continue
        kind = "bugs" if isinstance(rec, BugBatchRecord) else "replan"
        out.append(Unit(k, change_name_of(k), kind, None, False, None))
    return out


def plan_name(run: RunRecord) -> str | None:
    """The normalised change name that the run's `plan` step would plan, if valid."""
    raw = run.proposal.change if run.proposal is not None else None
    try:
        return check_change_name(change_name_of(raw)) if isinstance(raw, str) else None
    except ValueError:
        return None


def _plan_unit(s: dict, db: str, run: RunRecord | None = None) -> Unit | None:
    """The `plan` step of the pipeline entry that waits for a slot."""
    run = run if run is not None else _run_of(s, db)
    name = plan_name(run)
    if run.slot_wait is None or name is None:
        return None
    sw = run.slot_wait
    return Unit(f"{db}:{name}", name, "change", None, True, sw.since, sw.priority)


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


def _record_ids(rec: _Held) -> list[str]:
    epic = _id_or_none(rec.epic)
    return ([epic] if epic else []) + list(rec.tickets)


def batch_marked(s: dict, db: str, k: str) -> bool:
    """An expedite mark covers the open bug batch `k`: its change name or its ticket tree."""
    for rk, rec in _records(s, db, read_tickets=False):
        if rk == k and isinstance(rec, BugBatchRecord):
            name = change_name_of(k)
            marks = s.get("expedited") if isinstance(s, dict) else None
            return ticket_marked(s, db, _record_ids(rec)) or any(
                valid_mark(m) and m["db"] == db and m["kind"] == "change" and m["id"] == name
                for m in (marks if isinstance(marks, list) else [])
            )
    return False


def gate_marked(s: dict, db: str, ticket: str) -> bool:
    """An expedite mark covers the gate of `ticket`: its tree or its change (as flow.in_tree)."""
    if not ticket:
        return False
    marks = s.get("expedited") if isinstance(s, dict) else None
    if any(
        app_dispatch.mark_covers(m, s, db, ticket)
        for m in (marks if isinstance(marks, list) else [])
    ):
        return True
    for k, rec in _records(s, db, read_tickets=False):
        ids = _record_ids(rec)
        if ticket in ids and _marked(s, db, change_name_of(k) or "", ids[0], ids[1:]):
            return True
    return False


def _bug_priority(s: dict, db: str, k: str, rec: _Held, by_id: dict[str, object]) -> int:
    epic = _id_or_none(rec.epic) or ""
    members = [t for t in rec.tickets if t != epic]
    prios = [by_id.get(t) for t in members]
    name = change_name_of(k)
    return change_merge_priority(by_id.get(epic), prios, _marked(s, db, name, epic, members))


def waiting(
    s: dict, db: str, rows: list[dict] | None = None, *, run: RunRecord | None = None
) -> list[Unit]:
    """The bug batches waiting for a slot, and the `plan` step that waits for one."""
    recs = [(k, rec) for k, rec in _records(s, db, read_tickets=False) if _is_waiting(rec)]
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
            k,
            change_name_of(k),
            "bugs",
            None,
            True,
            rec.slot_waiting_since if isinstance(rec, BugBatchRecord) else None,
            _bug_priority(s, db, k, rec, by_id),
        )
        for k, rec in recs
    ]
    plan = _plan_unit(s, db, run)
    return out + ([plan] if plan else [])


def _rank(u: Unit) -> tuple[int, int, datetime, str]:
    return rank_key(u.priority, u.since, u.key)


def count(s: dict, db: str, *, read_tickets: bool = False, run: RunRecord | None = None) -> int:
    return len(units(s, db, read_tickets=read_tickets, run=run))


_KIND = {"change": UnitKind.CHANGE, "bugs": UnitKind.BUG_BATCH, "replan": UnitKind.MINI_CHANGE}
_WORD = {v: k for k, v in _KIND.items()}


def kind_word(kind: UnitKind) -> str:
    """The word `orch status` and `orch pipeline --json` show for a unit kind."""
    return _WORD.get(kind, "change")


def _repo_slots(
    s: dict,
    db: str,
    lim: int,
    read_tickets: bool,
    rows: list[dict] | None = None,
    run: RunRecord | None = None,
) -> RepoSlots:
    held = units(s, db, read_tickets=read_tickets, run=run)
    wait = []
    for u in waiting(s, db, rows, run=run):
        expedited = u.kind == "bugs" and batch_marked(s, db, u.key)
        wait.append(SlotUnit(u.key, u.name, _KIND[u.kind], u.priority, u.since, expedited))
    return RepoSlots(
        lim,
        tuple(u.key for u in held),
        tuple(wait),
        tuple(SlotUnit(u.key, u.name, _KIND[u.kind], plan=u.plan) for u in held),
    )


def slot_repo(
    s: dict,
    db: str,
    *,
    read_tickets: bool = False,
    run: RunRecord | None = None,
    rows: list[dict] | None = None,
) -> RepoSlots:
    """The change slots of `db`; a repo without a pipeline shows the default limit 1.

    A failing read raises, as the slot checks of the pipeline did.
    """
    lim = limit(db)
    return _repo_slots(s, db, lim if lim is not None else 1, read_tickets, rows, run)


def slot_facts(
    s: dict,
    db: str,
    *,
    read_tickets: bool = False,
    run: RunRecord | None = None,
    rows: list[dict] | None = None,
) -> AdmissionFacts:
    """Facts with the change slots of `db` only, for a caller that asks `decide` about them."""
    if limit(db) is None:
        return AdmissionFacts()
    repo = slot_repo(s, db, read_tickets=read_tickets, run=run, rows=rows)
    return AdmissionFacts(slots={db: repo})


def may_plan(
    s: dict,
    db: str,
    priority: int,
    since: str,
    expedited: bool,
    *,
    key: str = "",
    rows: list[dict] | None = None,
    run: RunRecord | None = None,
) -> bool:
    """Whether the waiting `plan` step takes a slot now (REQ-572, REQ-575)."""
    facts = slot_facts(s, db, run=run, rows=rows)
    return manager().decide(plan_request(db, priority, since, expedited, key), facts) is None


def plan_request(db: str, priority: int, since: str, expedited: bool, k: str) -> StartRequest:
    """The request of the `plan` step that asks for a new slot."""
    return StartRequest(
        UnitKind.CHANGE,
        db,
        k,
        expedited=expedited,
        new=True,
        asks_slot=True,
        priority=priority,
        since=since,
    )


def grant(s: dict, db: str, now: datetime, rows: list[dict] | None = None) -> None:
    """Give free slots to the waiting bug batches that the manager grants (REQ-572)."""
    if limit(db) is None:
        return
    try:
        facts = slot_facts(s, db, rows=rows)
        repo = facts.slots[db]
        repo_records = change_repo(s)
        n = len(repo.held)
        paths = {u.name: u.key.split(":", 1)[1] for u in repo.waiting}
        for ref in manager().grant(facts):
            path = paths[ref.key]
            held = repo_records.get(db, path)
            if not isinstance(held, BugBatchRecord):
                return
            repo_records.put(held.slot_granted())
            n += 1
            log(f"{path}: change slot granted ({n} of {repo.limit})")
    except Exception as e:  # noqa: BLE001 - a grant must never stop the pass
        log(f"{db}: slot grant failed: {type(e).__name__}: {one_line(str(e), 200)}")


def count_wip(
    open_by_db: Mapping[str, list[dict]],
    run_entries: dict[str, dict],
    gate_waits: Sequence[tuple[str, str, str]] = (),
) -> Wip:
    """The WIP of the open rows and the `runs` entries (REQ-576), keys sorted.

    `review` holds the `awaiting-review` tickets, `merging` the `ready-to-merge` tickets that the
    `merging` field of a running merge job's entry names, `queued` the other `ready-to-merge`
    tickets and `running_new` the tickets of a running new-work job (`new` is True) not already
    counted. `gate_waits` are the gates waiting for capacity as `(db, ticket, target)` in queue
    order: per target the first is free, each later ticket not counted above is `gated` (a
    ticket once). The WIP count is `review + queued + running_new + gated`.
    """
    named = {
        key(e["db"], e["merging"])
        for e in run_entries.values()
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
            if has_label(db, x, "awaiting-review"):
                review.append(k)
            elif has_label(db, x, "ready-to-merge"):
                (merging if k in named else queued).append(k)
    seen = set(review) | set(queued) | set(merging)
    running = {
        key(e["db"], e["tid"])
        for e in run_entries.values()
        if isinstance(e, dict)
        and e.get("kind") == "ticket"
        and e.get("new") is True
        and isinstance(e.get("db"), str)
        and isinstance(e.get("tid"), str)
    }
    seen |= running
    firsts: set[tuple[str, str]] = set()
    gated: dict[str, str] = {}
    for db, tid, target in gate_waits:
        k = key(db, tid)
        if (db, target) not in firsts:
            firsts.add((db, target))  # nothing moves its target before it: no conflict
        elif k not in seen and k not in gated:
            gated[k] = target
    return Wip(
        review=tuple(sorted(review)),
        queued=tuple(sorted(queued)),
        running_new=tuple(sorted(running - set(review) - set(queued) - set(merging))),
        merging=tuple(sorted(merging)),
        gated=tuple(sorted(gated.items())),
    )


def waiting_gates(s: dict) -> list[tuple[str, str, str]]:
    """The waiting gates as `(db, ticket, target branch)`, in queue order."""
    from .. import pool  # lazy: the pool is not part of the facts of a read-only caller

    return pool.gate_waits_with_targets(s)


def _lazy_wip(s: dict, open_by_db: Mapping[str, list[dict]] | None) -> Callable[[], Wip]:
    cache: list[Wip] = []

    def wip() -> Wip:
        if not cache:
            rows = open_by_db if open_by_db is not None else _open_rows()
            cache.append(count_wip(dict(rows), runs(s), waiting_gates(s)))
        return cache[0]

    return wip


def facts(
    s: dict,
    now: datetime,
    *,
    read_tickets: bool = False,
    open_by_db: Mapping[str, list[dict]] | None = None,
    with_slots: bool = True,
) -> AdmissionFacts:
    """Gather the facts of one pass; the WIP count is read when `wip()` is first called.

    `open_by_db` serves the WIP count and the priorities of waiting units (read only when a unit
    waits); `with_slots=False` skips the slot facts for a caller that asks only `hold`.
    """
    paused_providers = {
        p: utc_z(e["until"]) if e["until"] is not None else "unpause"
        for p, e in pause_entries(s, now).items()
        if e["active"]
    }
    entry = drain_entry(s)
    drain = Drain(entry["by"], entry["since"], entry["reason"]) if entry else None
    per_repo: dict[str, RepoSlots] = {}
    for db in getattr(C, "pipelines", {}) if with_slots else ():
        lim = limit(db)
        if lim is None:
            continue
        try:
            rows = open_by_db.get(db) if open_by_db is not None else None
            per_repo[db] = _repo_slots(s, db, lim, read_tickets, rows)
        except Exception as e:  # noqa: BLE001 - a failing read refuses new work this pass
            if db not in _LOGGED_FAILS:
                _LOGGED_FAILS.add(db)
                why = one_line(str(e), 200)
                log(f"{db}: admission facts unreadable: {type(e).__name__}: {why}")
            per_repo[db] = RepoSlots(lim, ("?",) * lim)  # full: nothing new, started work goes on
    from ..platform import schedule  # lazy: agentcli imports gitops and must not load it (REQ-255)

    return AdmissionFacts(
        paused=_pause_of(s, now),
        schedule_hold=frozenset(schedule.current().hold),
        drain=drain,
        paused_providers=paused_providers,
        wip_limit=getattr(C, "general", {}).get("wip_limit", 2),
        wip=_lazy_wip(s, open_by_db),
        slots=per_repo,
    )


hooks.register_feature(
    hooks.Feature(
        "drain",
        since="0.57.0",
        keys=(),
        docs="docs/guide/how/drain.md, docs/reference/cli.md",
        summary="orch drain starts no new work and lets the started work finish",
        default_on=True,
        commands=("drain", "undrain"),
    ),
    module=__name__,
)
