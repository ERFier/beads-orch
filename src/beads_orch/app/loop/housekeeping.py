"""The loop's per-pass work besides dispatch.

Moved from `loop` in legacy-dissolution P2-12.
"""

from __future__ import annotations

import copy
import subprocess
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from ...adapters.agents import InstallChanged
from ...adapters.beads import bd as beads
from ...adapters.beads.bd import (
    bd_close,
    has_label,
    issue,
    label_add,
    label_rm,
    labels,
    open_blockers,
    open_issues,
)
from ...adapters.notify import event as notify_event
from ...adapters.notify import safe, ticket_text
from ...core import approval as core_approval
from ...core.admission import StartRequest
from ...core.text import clean_reason, one_line
from ...core.units import UnitKind
from ...platform import journal, util
from ...platform.config import (
    AGENT_ANSWERERS,
    C,
    all_dbs,
    key,
)
from ...platform.hooks import emit
from ...platform.statelock import _rewrite_state
from ...platform.util import log, sweep_run_temps, utc_z
from ...services.admission import AdmissionFacts, Drain
from ...store.changes import changes as change_repo
from ...store.questions import questions as question_repo
from ...store.ranking import ranking as ranking_repo
from ...store.state import (
    load_state,
    pause_entries,
    save_state,
)
from ...store.tickets import tickets as ticket_repo
from ...store.work_packages import StateWorkPackages
from .. import (
    approval,
    candidates,
)
from ..admission import drain_entry, drain_progress, manager
from ..admission import facts as admission_facts
from ..kinds import summary
from .common import _DRAIN_SEEN, _SLOW_QUESTIONS, _WAITING, BD_CALLS_EVERY_S
from .order import _dispatch_until_text, read_ready


def sync_work_packages(s):
    """A system work package is done when no open ticket remains below its repo epic."""
    repo = StateWorkPackages(s)
    for wp in list(repo.packages()):
        sys_tid, target, epic = wp.key, str(wp.target), str(wp.epic)
        prefix = epic + "."
        if any(x["id"].startswith(prefix) for x in open_issues(target)):
            continue
        bd_close(target, epic, "All tickets done")
        label_rm(C.system, sys_tid, "awaiting-repo")
        bd_close(C.system, sys_tid, f"Done in {target} (epic {epic})")
        repo.finish(sys_tid)
        log(f"{sys_tid}: work package finished in {target}")


def withdraw_closed_questions(questions: list) -> None:
    """Withdraw each unanswered question whose ticket is closed (merged, closed by hand).

    Otherwise the asking ticket, unblocked by the closed question ticket, starts a paid agent
    run every pass only to find the question unanswered. Never stops the loop.
    """
    from .. import questions as app_questions

    for q in questions:
        retry = (
            q.answered_by == "orch"
            and (q.answer or "").startswith("withdrawn:")
            and q.mirror is not None
            and not q.extra.get("mirror_settled")
        )  # a withdrawal whose mirror close may have failed
        if (q.answer and not retry) or q.db not in C.repos:
            continue
        try:
            if not retry and issue(q.db, q.id).get("status") != "closed":
                continue
            app_questions.router().withdraw(q, "its question ticket was closed without an answer")
        except Exception as e:  # noqa: BLE001 - a withdrawal never stops the loop
            log(f"{q.id}: withdrawing the closed question failed: {type(e).__name__}")


def notify_human_tasks(s, ready_by_db: dict[str, list[dict]] | None = None):
    from .. import questions as app_questions

    questions = list(question_repo().questions())
    withdraw_closed_questions(questions)
    questions = list(question_repo().questions())
    if any(q.notify_deferred is True and not q.answer for q in questions):
        app_questions.router().release(questions)
    log_slow_questions([q.stored() for q in questions])
    if ready_by_db is None:
        ready_by_db = read_ready()
    for db, rows in ready_by_db.items():
        for r in rows:
            if (
                "human-task" in (labels(r) if "labels" in r else labels(issue(db, r["id"])))
                and key(db, r["id"]) not in s["notified"]
            ):
                notify_event(
                    "human-task",
                    f"{ticket_text(db, r['id'], r.get('title'))}\nClose it with bd when done.",
                    db=db,
                    subject=key(db, r["id"]),
                )
                s["notified"].append(key(db, r["id"]))


def log_slow_questions(questions: list[dict], now: float | None = None) -> None:
    """Log once per (db, question id) when an agent-answered question waits too long."""
    limit = (getattr(C, "general", None) or {}).get("question_wait_minutes", 60)
    if not limit:
        return
    now = time.time() if now is None else now
    for q in questions:
        qid = str(q.get("id"))
        k = key(str(q.get("db")), qid)
        if q.get("answer") or q.get("answerer") not in AGENT_ANSWERERS or k in _SLOW_QUESTIONS:
            continue
        try:
            asked = time.mktime(time.strptime(str(q.get("asked_at")), "%Y-%m-%d %H:%M"))
        except (ValueError, OverflowError):
            continue
        if now - asked > limit * 60:
            _SLOW_QUESTIONS.add(k)
            log(
                f"question {safe(qid, 80)} for {safe(q.get('answerer'), 20)} has waited "
                f"{int((now - asked) // 60)} min for {safe(q.get('blocks'), 80)}"
            )


DEADLOCK_AFTER_S = 600
# 'since': start of the continuous stall; 'alarmed': member-set signatures already alarmed.
_DEADLOCK: dict[str, Any] = {}


def _find_cycle(graph: dict[str, list[str]]) -> list[str]:
    """One cycle of a directed graph as a list of ids, or [] when it is acyclic (iterative)."""
    done: set[str] = set()
    for root in sorted(graph):
        if root in done:
            continue
        path = [root]
        on_path = {root}
        iters = [iter(graph.get(root, []))]
        while iters:
            nxt = next(iters[-1], None)
            if nxt is None:
                last = path.pop()
                done.add(last)
                on_path.discard(last)
                iters.pop()
                continue
            if nxt in on_path:
                return path[path.index(nxt) :]
            if nxt in done or nxt not in graph:
                continue
            path.append(nxt)
            on_path.add(nxt)
            iters.append(iter(graph[nxt]))
    return []


_BD_ERRORS = (RuntimeError, OSError, subprocess.SubprocessError, ValueError)


def _in_flight_open(db: str, s: dict) -> list[str]:
    """Ids of the open members of the in-flight changes of `db`."""
    ids: list[str] = []
    for rec in change_repo(s).changes(db):
        if rec.done or rec.blocked or not rec.integration:
            continue
        ids += [t for t in rec.tickets if isinstance(t, str)]
    return [t for t in dict.fromkeys(ids) if issue(db, t).get("status") not in (None, "closed")]


def _blocker_graph(db: str, start: list[str]) -> dict[str, list[str]]:
    """Open `blocks` dependencies reachable from `start`, as id -> open blockers."""
    graph: dict[str, list[str]] = {}
    queue = list(start)
    while queue:
        t = queue.pop()
        if t in graph:
            continue
        graph[t] = open_blockers(db, issue(db, t))
        queue += [b for b in graph[t] if b not in graph]
    return graph


def hold_deadlock(db: str, target: str) -> None:
    """Hold `target` for a human: the deadlock alarm's only label write."""
    label_add(db, target, "needs-human")


def deadlock_alarm(
    s: dict,
    ready_by_db: dict[str, list[dict]],
    busy: bool,
    now: float | None = None,
    after_s: float | None = None,
    paused: frozenset[str] = frozenset(),
    paused_until: dict | None = None,
    held: bool = False,
) -> str:
    """Alarm once when open tickets of in-flight changes exist, none is ready and nothing runs.

    Nothing of the in-flight changes is ready, no job runs and no question is open for `after_s`
    seconds: log and notify "no work can start: dependency cycle <ids>" (or "all open tickets
    blocked by <ids>") and set `needs-human` on one ticket of the cycle. Ready rows of other
    tickets do not count; a ticket whose provider is paused cannot start (`paused`,
    `paused_until` as the dispatcher sees them). A Beads failure is logged and the next pass
    retries. While the tickets are held (`held`: a pause or schedule hold) a ready member is not
    stuck, so the alarm is suspended; a cycle with no ready member still fires. Returns the
    message ('' when no alarm was raised).
    """
    now = time.time() if now is None else now
    after_s = DEADLOCK_AFTER_S if after_s is None else after_s
    try:
        if busy or any(not q.answer for q in question_repo().questions()):
            _DEADLOCK.clear()
            return ""
        from .order import dispatch_order

        startable = {
            (db, c.issue.get("id"))
            for db, c in dispatch_order(
                paused, paused_until, s, ready_by_db, open_by_db={}, quiet=True
            )
        }
        open_by_db: dict[str, list[str]] = {}
        for db in ready_by_db:
            live = _in_flight_open(db, s)
            if any((db, t) in startable for t in live):
                open_by_db = {}
                break
            # A ticket hold (pause/schedule) is deliberate, not a deadlock (ticket 5n7ai req. 2
            # 'none is ready'; drain/pause stalls belong to jc3p0): a ready member is not stuck.
            ready_ids = {r.get("id") for r in ready_by_db.get(db, [])}
            if held and any(t in ready_ids for t in live):
                open_by_db = {}
                break
            if live:
                open_by_db[db] = live
        if not open_by_db:
            _DEADLOCK.clear()
            return ""
        sig = repr(sorted((d, t) for d, ts in open_by_db.items() for t in ts))
        since = _DEADLOCK.setdefault("since", now)
        alarmed: set[str] = _DEADLOCK.setdefault("alarmed", set())
        if sig in alarmed or now - since < after_s:
            return ""
        graphs = {db: _blocker_graph(db, ts) for db, ts in sorted(open_by_db.items())}
        target, db, msg = "", "", ""
        for cdb, g in graphs.items():
            cycle = _find_cycle(g)
            if cycle:
                db = cdb
                msg = (
                    f"no work can start: dependency cycle {' -> '.join(safe(c, 80) for c in cycle)}"
                )
                target = cycle[0]
                break
        if not target:
            db, tids = sorted(open_by_db.items())[0]
            blockers = sorted({b for bs in graphs[db].values() for b in bs})
            msg = (
                f"no work can start: all open tickets blocked by "
                f"{', '.join(safe(b, 80) for b in blockers) or 'unknown'}"
            )
            target = tids[0]
        log(msg)
        notify_event("needs-human", msg, db=db, subject=key(db, target))
        hold_deadlock(db, target)
        alarmed.add(sig)  # alarmed for this set of tickets
        return msg
    except (*_BD_ERRORS, AttributeError) as e:  # a failing alarm never stops the loop
        log(f"deadlock check failed: {safe(str(e), 200)}")
        return ""


_DISPATCH_HELD: bool = False


def _expire_pauses(s, now) -> None:
    """Mark pauses whose `until` has passed as expired (ADR-0015 Decision 4)."""
    for p, e in pause_entries(s, now).items():
        if e["expired"] or e["until"] is None or e["until"] > now:
            continue
        s["paused"][p]["expired"] = True
        log(f"{p} available again")
        for k in [k for k in _WAITING if p in k]:
            del _WAITING[k]
        emit("provider_resumed", provider=p, cls=e["cls"])
        notify_event("provider-resumed", f"{safe(p, 100)} available again", subject=safe(p, 100))


def _bd_gc_due(s: dict, db: str, every_h: int, now: datetime, busy: bool) -> bool:
    """Whether the `bd gc` of `db` is due now (ADR-0115 Decision 3, REQ-564).

    No usable `at` is due and overdue; otherwise due after `every_h` hours, and while a job of
    the repo runs it waits until `at` is older than twice that.
    """
    entry = s.get("bd_gc", {}).get(db)
    at = util.parse_time(entry.get("at")) if isinstance(entry, dict) else None
    if at is None:
        return True
    age = now - at
    interval = timedelta(hours=every_h)
    return age >= interval and (not busy or age > 2 * interval)


def _run_bd_gc(s: dict, now: datetime, busy_dbs: set[str], stopping: Callable[[], bool]) -> bool:
    """Run each due `bd gc` in the main thread and record it; never raises (REQ-564, REQ-565)."""
    changed = False
    repos = getattr(C, "repos", None) or {}  # a test may stub the config without repos
    for db in sorted(repos):
        table = repos[db].get("bd_gc") if isinstance(repos[db], dict) else None
        if not isinstance(table, dict) or stopping():
            continue
        if not _bd_gc_due(s, db, int(table["every_h"]), now, db in busy_dbs):
            continue
        ok = False
        try:
            r = beads.gc(db)
            ok = r.ok
            journal.append_bd_gc(
                repo=db,
                ok=r.ok,
                duration_s=r.duration_s,
                store_before=r.store_before,
                store_after=r.store_after,
                reason=None if r.ok else r.reason,
            )
        except Exception as e:  # noqa: BLE001 - a collection never stops the loop
            log(f"bd gc {db} failed: {type(e).__name__}")
        s.setdefault("bd_gc", {})[db] = {"at": utc_z(now), "ok": ok}
        changed = True
    return changed


def _flush_bd_calls() -> None:
    """Write one bd-calls line per db with calls and reset the counts; never raises (REQ-569)."""
    try:
        for db, c in sorted(beads.take_counts().items()):
            journal.append_bd_calls(
                repo=db,
                calls=c["calls"],
                cache_hits=c["cache_hits"],
                run_s=c["run_s"],
                wait_s=c["wait_s"],
            )
    except Exception as e:  # noqa: BLE001 - a journal line never stops the loop
        log(f"bd calls journal failed: {type(e).__name__}")


def _bd_calls_tick(last: float) -> float:
    """Start of a pass: set the counting switch; flush when an hour passed since `last`."""
    try:
        beads.set_counting(journal.enabled())
    except Exception:  # noqa: BLE001 - an unreadable config means no counting, never a stop
        beads.set_counting(False)
    if time.monotonic() - last < BD_CALLS_EVERY_S:
        return last
    _flush_bd_calls()
    return time.monotonic()


def _log_dispatch_hold(dp: dict | None) -> None:
    """Log once when the dispatch pause starts to hold and once when it ends (ADR-0030)."""
    global _DISPATCH_HELD
    if dp is not None and not _DISPATCH_HELD:
        reason = clean_reason(dp["reason"])
        log(
            f"dispatch paused by {one_line(dp['by'], 64)} until {_dispatch_until_text(dp['until'])}"
            + (f": {reason}" if reason else "")
        )
        _DISPATCH_HELD = True
    elif dp is None and _DISPATCH_HELD:
        log("dispatch resumed")
        _DISPATCH_HELD = False


def _read_candidate(ident: str, db: str | None) -> bool | None:
    """True: an open candidate; False: none in any repo; None: unreadable, try next poll."""
    dbs = [db] if db and db in C.repos else list(all_dbs())
    failed = False
    for d in dbs:
        try:
            row = issue(d, ident)
        except subprocess.CalledProcessError as ex:
            text = f"{ex.stderr or ''} {ex.stdout or ''}".lower()
            if "not found" in text or "no issue" in text:
                continue  # this repo does not have the id
            log(f"candidates: reading {d} failed: {type(ex).__name__}")
            failed = True
            continue
        except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as ex:
            log(f"candidates: reading {d} failed: {type(ex).__name__}")
            failed = True
            continue
        if candidates.is_open_candidate(row, ident):
            return True
    return None if failed else False


def _unranked(s, e) -> tuple[str | None, list[str], bool]:
    """(trigger, ids to ask for, state changed) for marked or pinned ids in no ranking (REQ-552).

    Ids that are no open candidate go into `asked` at once, with no ticket. A bd error
    propagates before anything is written.
    """
    found = candidates.unranked(e, s.get("expedited"))
    live: list[tuple[str, str]] = []
    dead: list[str] = []
    for ident, kind, db in found:
        verdict = _read_candidate(ident, db)
        if verdict is True:
            live.append((ident, kind))
        elif verdict is False:
            dead.append(ident)
    changed = bool(dead)
    if dead:
        candidates.put_ranking(s, ranking_repo(s).ranking().asked_noted(dead))
    if not live:
        return None, [], changed
    first, kind = live[0]
    more = len(live) - 1
    reason = f"{kind} {first}, not in the ranking" + (f" and {more} more" if more else "")
    return reason, [i for i, _k in live], changed


def _store_complete(s: dict, before: object, after: object) -> None:
    """Write only `complete` of the drain, under the state lock, if the same drain is still set.

    The pass read the state before it asked Beads; an `orch undrain` or a new `orch drain` that
    landed meanwhile must win, so the disk entry is re-checked here (ADR-0138 Decision 8).
    """
    ident = ("by", "since", "reason")
    mine = after if isinstance(after, dict) else {}

    def apply(disk: dict) -> dict:
        cur = disk.get("drain")
        if not isinstance(cur, dict) or any(cur.get(k) != mine.get(k) for k in ident):
            log("drain: changed on disk meanwhile; kept the operator's change")
            return disk
        new = {k: v for k, v in cur.items() if k != "complete"}
        if mine.get("complete") is not None:
            new["complete"] = mine["complete"]
        disk["drain"] = new
        return disk

    _rewrite_state(apply, "drain")
    # Adopt the disk value so a later save_state of s sees no change of its own.
    disk_now = load_state().get("drain")
    if disk_now is None:
        s.pop("drain", None)
    else:
        s["drain"] = disk_now
    base = getattr(s, "_base", None)
    if isinstance(base, dict):
        if disk_now is None:
            base.pop("drain", None)
        else:
            base["drain"] = copy.deepcopy(disk_now)


def _drain_pass(s: dict, now: datetime, facts: AdmissionFacts, running: int) -> None:
    """Log the start of a drain once and let the drain write or clear `complete`."""
    if facts.drain is None:
        _DRAIN_SEEN[0] = False
        return
    if not _DRAIN_SEEN[0]:
        _DRAIN_SEEN[0] = True
        log("drain: started")
    try:
        before = s.get("drain")
        drain_progress(s, admission_facts(s, now), running, now=now)
        after = s.get("drain")
        if after != before:
            _store_complete(s, before, after)
    except Exception as e:  # noqa: BLE001 - a drain never stops the loop
        log(f"drain: progress failed: {type(e).__name__}")


def _rank_triggers(s, now):
    """Create one ranking ticket when a trigger is due; never stops the loop (ADR-0025 D9)."""
    try:
        entry = drain_entry(s)
        drain = Drain(entry["by"], entry["since"], entry["reason"]) if entry else None
        request = StartRequest(UnitKind.RANKING, "", new=True)
        if manager().decide(request, AdmissionFacts(drain=drain)) is not None:
            return  # a drain starts no new ranking (ADR-0138 Decision 7)
        e = ranking_repo(s).ranking()
        done_keys = sorted(f"{r.ref.db}:{r.ref.key}" for r in change_repo(s).changes() if r.done)
        reason, seen = candidates.due(e, C.candidates, done_keys, now)
        changed = e.done_seen is None or tuple(seen) != e.done_seen
        if changed:
            candidates.put_ranking(s, e.done_seen_noted(seen))
        try:
            asked: list[str] = []
            if (
                not reason
                and candidates.rank_role_problem() is None
                and candidates.open_ticket(s) is None
            ):
                reason, asked, noted = _unranked(s, e)
                changed = changed or noted
            if reason:
                made, _db, tid = candidates.request(s, reason, now, asked=asked)
                changed = True
                if made:
                    log(f"candidates: ranking ticket {tid} created ({reason})")
        finally:
            if changed:
                save_state(s)
    except Exception as ex:  # noqa: BLE001 - a trigger must never stop the loop
        log(f"candidates: trigger failed: {type(ex).__name__}")


def _summarize_waiting(s, stop, halt=None, *, held: bool = False):
    """Run the review summary once for each unit that waits for approval (ADR-0024 Decision 4)."""
    if held:
        return
    repo = ticket_repo(s)
    for rec in list(repo.tickets()):
        if stop():
            return
        sm = core_approval._plain(rec.approval_summary)
        if not isinstance(sm, dict) or not approval.summary_retry_due(sm):
            continue
        db, tid = rec.ref.db, rec.ref.key
        try:
            waiting = (
                db in C.repos
                and (x := issue(db, tid)).get("status") != "closed"
                and has_label(db, x, "ready-to-merge")
                and (a := approval.stored(s, db, tid)) is not None
                and a["human"] is True
                and a["fingerprint"]["tip"] == sm.get("tip")
            )
        except Exception as e:  # noqa: BLE001 - a summary must never stop the loop
            log(f"{tid}: summary check failed: {type(e).__name__}")
            continue
        if waiting:
            if (
                sm.get("status") == "skipped"
                and sm.get("reason") == core_approval.SUMMARY_NO_TOOL
                and not summary.summary_tool_free(s, db, tid)
            ):
                continue  # still paused: nothing changed, so no write, log or notification
            try:
                summary.summarize(db, tid, s)
            except InstallChanged as e:  # REQ-19: stop the loop, keep the unit as it is
                log(str(e))
                save_state(s)
                if halt is not None:
                    halt()
                return
        else:
            cur = repo.get(db, tid)
            if cur is not None:
                repo.put(
                    cur.evolve(
                        approval_summary={
                            **core_approval._plain(cur.approval_summary or {}),
                            "status": "skipped",
                            "reason": "no longer waiting",
                            "at": utc_z(),
                        }
                    )
                )
            log(f"{tid}: summary skipped: no longer waiting")
        save_state(s)


def _sweep_temp() -> None:
    """Remove per-run temp dirs a killed run left under `[workspace] temp_root` (ADR-0042).

    Runs at startup, when no run of this process exists; dirs of another live orch process and
    entries not named like a run dir are kept. The system temp dir is never read. Never raises.
    """
    root = C.tmp_root
    if root is None:
        return
    try:
        sw = sweep_run_temps(root)
    except Exception as e:  # noqa: BLE001 - a sweep must never stop the start
        log(f"temp sweep failed: {type(e).__name__}")
        return
    if sw.removed or sw.failed:
        log(
            f"removed {sw.removed} stale temp dir(s) under {root}"
            + (f", {sw.failed} left" if sw.failed else "")
        )
    if sw.busy:
        log(f"kept {sw.busy} temp dir(s) of another running orch under {root}")
    if sw.foreign:
        shown = ", ".join(one_line(n, 60) for n in sw.foreign[:5])
        more = f" and {len(sw.foreign) - 5} more" if len(sw.foreign) > 5 else ""
        log(f"kept {len(sw.foreign)} entries under {root} not made by orch: {shown}{more}")
