"""The admission facts of one pass and the drain state (ADR-0138 Decisions 3, 7 and 8).

`facts` gathers what `services.admission.AdmissionManager` decides from: the pauses and holds,
the drain, the change slots of every repo with a pipeline and a lazy WIP count. It reads `bd`
only where the code it replaces does: the slot enumeration (with `read_tickets`) and the open
rows for the WIP count, and those only when a stage-4 ticket asks for room. A failing read is
logged and means "refuse new work, admit started work" for that pass. `loop` and the read model call it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime

from .. import flow, schedule, slots
from ..beads import has_label, open_issues
from ..config import C, all_dbs, key
from ..core.units import RunState, UnitKind
from ..services.admission import (
    AdmissionFacts,
    AdmissionManager,
    Drain,
    Pause,
    RepoSlots,
    SlotUnit,
    Wip,
)
from ..state import clean_reason, dispatch_pause, pause_entries, runs
from ..store.runs import runs as run_repo
from ..util import log, parse_time, utc_z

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
        log(f"drain: open tickets unreadable: {type(e).__name__}: {flow.one_line(str(e), 200)}")
        return 1
    left = sum(len(r.held) for r in facts.slots.values()) + _started_runs(s)
    for db, db_rows in rows.items():
        for x in db_rows:
            if has_label(db, x, "awaiting-review") or has_label(db, x, "ready-to-merge"):
                left += 1
                continue
            cand = flow.Candidate(db, x, "", "work", 0, None)
            if flow.stage(cand, s, db_rows) < 4:
                left += 1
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


def _repo_slots(
    s: dict, db: str, limit: int, read_tickets: bool, rows: list[dict] | None = None
) -> RepoSlots:
    held = slots.units(s, db, read_tickets=read_tickets)
    wait = []
    for u in slots.waiting(s, db, rows):
        expedited = u.kind == "bugs" and slots.batch_marked(s, db, u.key)
        wait.append(SlotUnit(u.key, u.name, _kind(u.kind), u.priority, u.since, expedited))
    return RepoSlots(limit, tuple(u.key for u in held), tuple(wait))


def _kind(k: str) -> UnitKind:
    return UnitKind.BUG_BATCH if k == "bugs" else UnitKind.CHANGE


def count_wip(open_by_db: Mapping[str, list[dict]], run_entries: dict[str, dict]) -> Wip:
    """The WIP of the open rows and the `runs` entries (REQ-576), keys sorted.

    `review` holds the `awaiting-review` tickets, `merging` the `ready-to-merge` tickets that the
    `merging` field of a running merge job's entry names, `queued` the other `ready-to-merge`
    tickets and `running_new` the tickets of a running new-work job (`new` is True) not already
    counted. The WIP count is `review + queued + running_new`.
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
    return Wip(
        review=tuple(sorted(review)),
        queued=tuple(sorted(queued)),
        running_new=tuple(sorted(running - seen)),
        merging=tuple(sorted(merging)),
    )


def _lazy_wip(s: dict, open_by_db: Mapping[str, list[dict]] | None) -> Callable[[], Wip]:
    cache: list[Wip] = []

    def wip() -> Wip:
        if not cache:
            rows = open_by_db if open_by_db is not None else _open_rows()
            cache.append(count_wip(dict(rows), runs(s)))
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
        lim = slots.limit(db)
        if lim is None:
            continue
        try:
            rows = open_by_db.get(db) if open_by_db is not None else None
            per_repo[db] = _repo_slots(s, db, lim, read_tickets, rows)
        except Exception as e:  # noqa: BLE001 - a failing read refuses new work this pass
            if db not in _LOGGED_FAILS:
                _LOGGED_FAILS.add(db)
                why = flow.one_line(str(e), 200)
                log(f"{db}: admission facts unreadable: {type(e).__name__}: {why}")
            per_repo[db] = RepoSlots(lim, ("?",) * lim)  # full: nothing new, started work goes on
    return AdmissionFacts(
        paused=_pause_of(s, now),
        schedule_hold=frozenset(schedule.current().hold),
        drain=drain,
        paused_providers=paused_providers,
        wip_limit=getattr(C, "general", {}).get("wip_limit", 2),
        wip=_lazy_wip(s, open_by_db),
        slots=per_repo,
    )
