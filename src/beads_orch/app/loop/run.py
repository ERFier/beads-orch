"""The dispatcher loop, orch run.

Moved from `loop` in legacy-dissolution P2-12.
"""

from __future__ import annotations

import os
import signal
import sys
import threading
import time
import traceback
from datetime import UTC, datetime
from functools import partial

from ...adapters import containers
from ...adapters.agents import write_agent_wrapper
from ...adapters.beads import bd as beads
from ...adapters.beads import tracker
from ...adapters.beads.bd import (
    HOLD_LABELS,
    issue,
    labels,
    set_status,
)
from ...adapters.git.ops import ensure_excludes
from ...core.text import one_line
from ...platform import progress, schedule, secrets, util
from ...platform.config import (
    C,
    ConfigError,
    key,
)
from ...platform.hooks import load_plugins
from ...platform.instance import instance_id
from ...platform.util import abort_registered, clear_abort, log
from ...store.state import (
    dispatch_pause,
    load_state,
    pause_entries,
    remove_run,
    runs,
    save_state,
)
from .. import (
    archreview,
    basegate,
    pool,
    specs,
)
from .. import debt as app_debt
from .. import events as app_events
from .. import merge as app_merge
from ..admission import facts as admission_facts
from ..admission import manager
from ..gitops import (
    check_changes,
    merge_keys,
)
from ..pipeline import release as pipeline_release
from ..pipeline import run as pipeline
from ..shared import migrate
from .common import JOIN_S, SLICE_S
from .housekeeping import (
    _bd_calls_tick,
    _drain_pass,
    _expire_pauses,
    _flush_bd_calls,
    _log_dispatch_hold,
    _rank_triggers,
    _run_bd_gc,
    _sweep_temp,
    deadlock_alarm,
    notify_human_tasks,
    sync_work_packages,
)
from .jobs import (
    RefusalWatch,
    _apply_flags,
    _file_follow_ups,
    _run_merge_job,
    _run_pipeline_job,
    _run_summary_job,
    _run_ticket_fn,
)
from .merges import _merge_queues, _sync_review_requests
from .order import _prune_expedited, _until_text, pick_ticket, read_ready
from .recovery import (
    _acquire_lock,
    _claimed_in_progress,
    _exec_restart,
    _interrupted_tickets,
    _orphaned_in_progress,
    _progress_mark,
    _recover_review,
    _unchanged,
    recover_restarts,
)


def run(once=False, max_tickets=None):
    from .. import preflight

    # Graceful shutdown on SIGINT / SIGBREAK (REQ-9, ADR-0006 Decision 5).
    # First interrupt: set stop_requested, log, finish current ticket (idle_wait sees the flag
    # within one collect slice).
    # Second interrupt: raise KeyboardInterrupt so the ticket is aborted and orch exits 130.
    stop_requested = [False]
    started_at = datetime.now(UTC)
    jobs = pool.Pool()

    def _running_names() -> list[str]:
        """Ticket or target of every running job, for the stop message."""
        names = []
        for j in jobs.running():
            names.append(j.tid or ", ".join(sorted(j.keys)))
        return names

    _wake = threading.Event()

    def _on_interrupt(signum, frame):
        if stop_requested[0]:
            raise KeyboardInterrupt
        # The handler runs between bytecodes of the main thread, which may hold the lock of an
        # event: it sets plain values, calls os.write and takes only re-entrant locks
        # (Pool._condition). Never Event.set/clear, Lock.acquire or print (ADR-0006).
        stop_requested[0] = True
        tid = ", ".join(_running_names())
        # No print here: the handler runs between bytecodes, possibly inside a print/flush of
        # the same BufferedWriter, which raises "reentrant call". os.write bypasses the buffer.
        msg = f"stopping after {tid}" if tid else "stopping"
        line = f"[orch {time.strftime('%H:%M:%S')}] {msg}\n"
        util.console_write(line)

    signal.signal(signal.SIGINT, _on_interrupt)
    if sys.platform == "win32":
        signal.signal(signal.SIGBREAK, _on_interrupt)

    util.open_console_log(C.data / "console.log")
    release = _acquire_lock(C.data / "orch.lock")
    try:
        # No other orch of the workspace runs now (ADR-0046): leftovers are safe to remove.
        try:
            if containers.settings(C) is not None:
                containers.cleanup(C)
        except Exception as e:  # noqa: BLE001 - a failing clean-up never stops the loop
            log(f"engine clean-up at start failed: {one_line(str(e))}")
        preflight.check(C)
        for line in secrets.unresolved(C.raw, C.keyring_service):
            log(line)
        try:
            write_agent_wrapper(C.data / "bin")
        except ValueError as e:
            print(f"orch run: {e}")
            raise SystemExit(2) from None
        load_plugins()
        try:
            pipeline_release.migrate_follow_ups()
        except Exception as e:  # noqa: BLE001 - the migration never stops the start
            log(f"follow-up: migration failed: {e!r}")
        try:
            app_events.drain()
        except Exception as e:  # noqa: BLE001 - delivery never stops the start
            log(f"events: drain failed: {e!r}")
        try:
            pipeline.check_steps(C)
        except ConfigError as e:
            print(f"orch run: {e}", file=sys.stderr)
            raise SystemExit(2) from None
        try:
            layers = C.layers
            schedule.start(
                data=layers.machine_raw if layers is not None else None,
                version=layers.machine_version if layers is not None else None,
            )
        except schedule.ScheduleError as e:
            print(f"orch run: {e}", file=sys.stderr)
            raise SystemExit(2) from None
        ensure_excludes()
        _sweep_temp()

        # Startup: recover a ticket left by a dead run; list other possibly-orphaned tickets.
        s = load_state()
        try:
            app_debt.migrate_state(s)  # stored by the next save_state of this start
        except Exception as e:  # noqa: BLE001 - the migration never stops the start
            log(f"debt: migration failed: {e!r}")
        recovered: set[str] = set()
        stale = list(runs(s).items())
        old = s.get("running")
        if isinstance(old, dict):
            stale.append(("running", old))
        mine = instance_id()
        try:
            claimed = _claimed_in_progress()  # one scan, for the migration and the recovery
        except Exception as e:  # noqa: BLE001 - a failing bd read never stops the loop
            log(f"claim scan skipped: {e}")
            claimed = []
        if "merges" not in s:
            app_merge.migrate_steps(s, _interrupted_tickets(stale, claimed))
            save_state(s)  # `resume_all` reads the stored section
        resumed = app_merge.resume_all(s, busy=set())
        for stale_id, entry in stale:
            # We hold the lock and only the lock holder writes entries, so they are stale.
            # The PID is kept for diagnosis only: PIDs are reused, so it proves nothing.
            rdb, rtid = entry.get("db"), entry.get("tid")
            if rtid and rdb:
                recovered.add(rtid)
                mi = issue(rdb, rtid)
                holds = HOLD_LABELS & set(labels(mi))
                if mi.get("status") != "closed" and (not holds or holds == {"awaiting-review"}):
                    # a failing scan raises here: the marker stays and the next start retries
                    adopted = _recover_review(rdb, rtid, entry, s)
                    if adopted is None:
                        from ..kinds.common import needs_human

                        needs_human(rdb, rtid, "several reviews of an interrupted run")
                    elif not holds:
                        set_status(rdb, rtid, "open")
                        if not adopted:
                            log(f"recovered interrupted run: {rtid}")
            remove_run(s, stale_id)
        if stale:
            s.pop("running", None)
            save_state(s)
        for cdb, ci, who in claimed:
            ctid = ci["id"]
            if ctid in recovered:
                continue
            if who == mine:
                if (cdb, ctid) in resumed:
                    continue  # finished by `resume_all` just now; `ci` predates that merge
                if not HOLD_LABELS & set(labels(ci)):
                    tracker(cdb).recover_claim(ctid)
                    recovered.add(ctid)
                    log(f"recovered interrupted run: {ctid} (claim)")
            else:
                log(f"claimed by another orch instance {who}: {ctid}")
        for odb, otid in _orphaned_in_progress(skip_tid=recovered):
            log(f"possibly orphaned in_progress: {otid} ({odb})")
        migrate(s)
        save_state(s)

        pipeline.note_start(s)
        clear_abort()
        pool.install(
            pool.Admission(waiting_path=C.data / "pool.json", stopping=lambda: stop_requested[0])
        )
        pool.install_pool(jobs)
        progress.install(C.data / "activity.json")
        done = 0
        job_counter = 0
        # Tickets whose last run changed nothing: skipped until idle (docs/architecture.md, loop).
        stalled: set[tuple[str, str]] = set()
        # Ended ticket jobs, judged on the next read of the ready rows.
        pending: list[tuple[str, str, str]] = []
        marks: dict[str, tuple[str, str, str]] = {}  # job id -> (db, tid, mark before)
        restarts: list[pipeline.Restart] = []
        skipped_ticks: set[str] = set()
        interrupted = False
        failed_exit = False

        def collect(timeout: float) -> int:
            """Take over the ended jobs: log failures, note stops, restarts and ticket marks."""
            progress.beat()
            ended = jobs.wait(timeout)
            for job in ended:
                if isinstance(job.error, KeyboardInterrupt):
                    if job.kind == "ticket" and job.db and job.tid:
                        set_status(job.db, job.tid, "open")
                    raise job.error  # an interrupt raised inside a job is the scheduler's
                err = job.error
                if isinstance(err, pool.StartCancelled):
                    # waiting for admission when the stop came: it never started; reopen it
                    if job.kind == "ticket" and job.db and job.tid:
                        set_status(job.db, job.tid, "open")
                    err = None
                if err is not None:
                    name = job.tid or job.kind
                    log(f"{name}: job failed: {type(err).__name__}")
                    log("".join(traceback.format_exception(err)).rstrip())
                    stop_requested[0] = True
                    _wake.set()
                elif job.result == "install-changed":
                    stop_requested[0] = True
                elif isinstance(job.result, pipeline.Restart):
                    restarts.append(job.result)
                mark = marks.pop(job.id, None)
                if mark is not None and not stop_requested[0]:
                    pending.append(mark)
            if ended:
                save_state(s)  # adopt what the jobs saved
            return len(ended)

        def drain() -> None:
            collect(0)
            while jobs.running():
                collect(SLICE_S)
            collect(0)

        def exec_restart() -> None:
            """Drain the jobs, then re-execute orch for a collected restart (ADR-0026 Decision 7).

            Called before every wait and before every exit, so a restart collected at any point
            runs before the loop idles or ends.
            """
            nonlocal release
            drain()
            if restarts:
                first, rest = restarts[0], restarts[1:]
                restarts.clear()
                # the exec returned (stop or failure): `rest` shares its outcome (wo9pm.4)
                release = _exec_restart(s, first, release, lambda: stop_requested[0], rest=rest)

        serial_waiting = [False]

        def offer_pipelines(skipped: set[str]) -> None:
            """Offer one tick per repo with a pipeline; a tick refused for a slot is logged once."""
            now = datetime.now(UTC)
            if manager().hold("pipeline", admission_facts(s, now, with_slots=False)):
                return
            pipeline.drop_orphans(s)
            for db in pipeline.pipeline_repos():
                if stop_requested[0] or restarts:
                    break
                cheap = pipeline.is_cheap(s, db)
                job = offer(
                    "pipeline" if cheap else "pipeline-step",
                    {pool.pipeline_key(db)},
                    partial(
                        _run_pipeline_job,
                        db,
                        now,
                        started_at,
                        lambda: stop_requested.__setitem__(0, True),
                        lambda: stop_requested[0],
                    ),
                    db=db,
                )
                if job is not None or cheap or pool.pipeline_key(db) in jobs.owned:
                    skipped.discard(db)
                elif db not in skipped:
                    skipped.add(db)
                    log(f"pipeline {db}: tick skipped, no free job slot")

        def serial_wait() -> None:
            """max_parallel 1: wait for the counted job, offering the cheap pipeline ticks."""
            if serial_waiting[0]:
                return  # an offer of the tick below: the outer wait collects it
            serial_waiting[0] = True
            try:
                collect(0)
                last = time.monotonic()
                skipped: set[str] = set()
                while jobs.running():
                    collect(SLICE_S)
                    if (
                        jobs.counted_running()
                        and time.monotonic() - last >= getattr(C, "general", {}).get("poll_s", 30)
                        and not stop_requested[0]
                        and not restarts
                    ):
                        last = time.monotonic()
                        offer_pipelines(skipped)
            finally:
                serial_waiting[0] = False
            collect(0)

        def idle_wait(limit: float) -> None:
            _wake.clear()
            end = time.monotonic() + limit
            parked = jobs.parks()
            while not _wake.is_set() and not stop_requested[0]:
                left = end - time.monotonic()
                if left <= 0 or collect(min(left, SLICE_S)):
                    break
                if jobs.parks() != parked:
                    break  # a job parked: its slot is free, offer work again

        watch = RefusalWatch(lambda: bool(jobs.running()))

        def ticket_refusal(keys) -> str | None:
            return (
                pipeline.restart_block_reason()
                or pipeline.agent_block_reason()
                or jobs.refusal("ticket", keys)
            )

        def offer(kind, keys, fn, *, db=None, tid=None, mark=None):
            nonlocal job_counter
            job_counter += 1
            job_id = f"{os.getpid()}-{job_counter}"
            if kind in pool.AGENT_JOB_KINDS:
                # REQ-154 (i): no agent job starts while a command step is pending or after a
                # change of the installation; the decision and the start share one lock.
                with pipeline.agent_start() as ok:
                    job = jobs.start(kind, keys, fn, job_id=job_id, db=db, tid=tid) if ok else None
            else:
                # a pending restart-self starts no job of any kind (the flag is published by the
                # pipeline job under this lock before it ends)
                with pipeline.job_start() as ok:
                    job = jobs.start(kind, keys, fn, job_id=job_id, db=db, tid=tid) if ok else None
            if job is None:
                return None
            if mark is not None:
                marks[job.id] = mark
            if schedule.current().max_parallel == 1:
                serial_wait()  # one job at a time: today's order
            return job

        merge_refused: dict[tuple[str, str], str] = {}
        # New-work jobs started by this loop, job id -> ticket key: they count against wip_limit
        # from the start, before the job thread has written its own `runs` entry.
        new_jobs: dict[str, str] = {}
        bd_calls_at = time.monotonic()
        try:
            while (max_tickets is None or done < max_tickets) and not stop_requested[0]:
                bd_calls_at = _bd_calls_tick(bd_calls_at)
                with beads.pass_cache():
                    C.reload_if_changed()
                    schedule.reload_if_changed()
                    schedule.update(datetime.now(UTC))
                    s = load_state()
                    now = datetime.now(UTC)
                    _expire_pauses(s, now)
                    if _run_bd_gc(
                        s,
                        now,
                        {j.db for j in jobs.running() if j.db},
                        lambda: stop_requested[0],
                    ):
                        save_state(s)
                    dp = dispatch_pause(s, now)
                    paused = dp is not None and dp["active"]
                    _log_dispatch_hold(dp if paused else None)
                    hold_facts = admission_facts(s, now, with_slots=False)
                    held = manager().hold("tickets", hold_facts) is not None
                    _drain_pass(s, now, hold_facts, len(jobs.running()))
                    active = {p: e for p, e in pause_entries(s, now).items() if e["active"]}
                    paused_until = {p: _until_text(e["until"]) for p, e in active.items()}
                    sync_work_packages(s)
                    app_merge.resume_all(s, busy={k for j in jobs.running() for k in j.keys})
                    specs.sync_specs(s)
                    _apply_flags(s)
                    check_changes(s)
                    open_by_db: dict[str, list[dict]] = {}
                    _prune_expedited(s, open_by_db)
                    save_state(s)
                    merge_waiting: dict | None = None
                    if manager().hold("merges", hold_facts) is None and not restarts:
                        if _sync_review_requests(s):
                            save_state(s)
                        queues = _merge_queues(s)
                        save_state(s)
                        for db, target, rows in queues:
                            keys = {pool.target_key(db, target)}
                            for x in rows:
                                keys |= merge_keys(db, x["id"], target, s)
                            keys.update(pool.ticket_key(db, x["id"]) for x in rows)
                            mjob = offer(
                                "merge", keys, partial(_run_merge_job, db, target, rows), db=db
                            )
                            if mjob is None:
                                why = jobs.refusal("merge", keys)
                                if not (why and why.startswith("key ")):
                                    continue  # capacity only: not a key contention, not reported
                                if merge_waiting is None:
                                    merge_waiting = {"db": db, "target": target, "reason": why}
                                if merge_refused.get((db, target)) != why:
                                    merge_refused[(db, target)] = why
                                    log(f"merge {db} -> {target}: queue job waits, {why}")
                            else:
                                merge_refused.pop((db, target), None)
                        if basegate.due_dbs():  # a job: a full gate must not stall the loop
                            offer("merge", {"base-gate"}, lambda job, s=s: basegate.run_due(s))
                    pool.write_refusal(C.data / "merge-refusal.json", merge_waiting)
                    app_debt.run_pass(s)
                    archreview.file_reviews(s)
                    save_state(s)
                    if not restarts:
                        offer(
                            "summary",
                            {pool.SUMMARY_KEY},
                            partial(
                                _run_summary_job,
                                lambda: stop_requested[0],
                                lambda: stop_requested.__setitem__(0, True),
                                held,
                            ),
                        )
                    if not stop_requested[0]:
                        _rank_triggers(s, now)
                        pipeline.prune_agent_holds()
                        for what in pipeline.sweep_agent_holds(s, jobs.owned):
                            log(f"dispatch: dropped a stale agent block: {what}")
                        _file_follow_ups(s)
                        if manager().hold("pipeline", hold_facts) is not None:
                            pipeline.release_agent_hold()  # a held pipeline never starves agents
                        else:
                            offer_pipelines(skipped_ticks)
                        if restarts:
                            exec_restart()  # an exec would end the other jobs
                    collect(0)  # judge jobs that ended since the last pass against fresh rows
                    ready_by_db = read_ready()
                    notify_human_tasks(s, ready_by_db)
                    deadlock_alarm(
                        s,
                        ready_by_db,
                        bool(jobs.running()),
                        paused=frozenset(active),
                        paused_until=paused_until,
                        held=held,
                    )
                    save_state(s)
                    for pdb, ptid, pbefore in pending:
                        if (
                            _unchanged((pdb, ptid, pbefore), ready_by_db, s)
                            and (pdb, ptid) not in stalled
                        ):
                            stalled.add((pdb, ptid))
                            log(f"{ptid}: run changed nothing, skipped until idle")
                    pending.clear()
                    started = False
                    refused: tuple[str | None, str] | None = None
                    live = {j.id for j in jobs.running()}
                    for jid in [k for k in new_jobs if k not in live]:
                        del new_jobs[jid]
                    started_new: set[str] = set(new_jobs.values())
                    while (
                        (max_tickets is None or done < max_tickets)
                        and not stop_requested[0]
                        and not restarts
                        and jobs.free_slots()
                    ):
                        owned = jobs.owned
                        # A merge job claims the ticket key of every row in its queue, also of an
                        # epic whose change merge only waits (for a resolution ticket below it);
                        # only the exact key is blocked for it, not the descendants.
                        subtree_owned = jobs.subtree_owned
                        # An ended ticket job is judged at the next read: no re-pick from stale
                        # rows,
                        # and its descendants wait too (labels copied from it may be stale).
                        unjudged = {m[:2] for m in marks.values()} | {m[:2] for m in pending}
                        db, i, role, new = pick_ticket(
                            frozenset(active),
                            paused_until,
                            s,
                            {
                                d: [
                                    r
                                    for r in rs
                                    if (d, r.get("id")) not in stalled
                                    and (d, r.get("id")) not in unjudged
                                    and pool.ticket_key(d, str(r.get("id"))) not in owned
                                    and not any(
                                        str(r.get("id")).startswith(t + ".")
                                        for ud, t in unjudged
                                        if ud == d
                                    )
                                    and not any(
                                        pool.ticket_key(d, str(r.get("id"))).startswith(k + ".")
                                        for k in subtree_owned
                                    )
                                ]
                                for d, rs in ready_by_db.items()
                            },
                            open_by_db=open_by_db,
                            held=held,
                            started=frozenset(started_new),
                        )
                        if not i:
                            break
                        try:
                            before = _progress_mark(db, i["id"], i, s)
                        except Exception as e:  # noqa: BLE001 - the guard must never stop the loop
                            log(f"{i['id']}: progress check failed: {type(e).__name__}")
                            before = ""
                        job = offer(
                            "ticket",
                            {pool.ticket_key(db, i["id"])},
                            partial(_run_ticket_fn, db, i, role, new),
                            db=db,
                            tid=i["id"],
                            mark=(db, i["id"], before),
                        )
                        if job is None:
                            refused = (
                                i["id"],
                                ticket_refusal({pool.ticket_key(db, i["id"])}) or "start refused",
                            )
                            break
                        started = True
                        if new:
                            started_new.add(key(db, i["id"]))
                            new_jobs[job.id] = key(db, i["id"])
                        done += 1
                        if schedule.current().max_parallel == 1:
                            break  # one job per pass, as before
                    if (
                        refused is None
                        and not started
                        and not stop_requested[0]
                        and not restarts
                        and not jobs.running()
                        and not jobs.free_slots()
                        and any(ready_by_db.values())
                    ):
                        refused = (None, "no free slot")
                    if refused is None and (why := pipeline.restart_block_reason()):
                        refused = (None, why)
                    watch.note(C.data / "dispatch-refusal.json", *(refused or (None, None)))
                    if restarts:  # collected since the restart block: run it before any wait
                        exec_restart()
                        continue
                    if started and schedule.current().max_parallel == 1 and not jobs.running():
                        continue
                    if jobs.running():
                        idle_wait(C.general.get("poll_s", 30))
                        continue
                    if not started:
                        collect(0)
                        if pending or jobs.running() or restarts:
                            continue  # a completion found now needs a fresh read first
                        stalled.clear()  # idle: no job runs and nothing started, so retry them
                        if once or stop_requested[0]:
                            break
                        idle_wait(C.general.get("poll_s", 30))
            exec_restart()  # a restart collected in the last pass or the final drain runs too
            if jobs.failed:
                failed_exit = True
        except KeyboardInterrupt:
            interrupted = True
            running = jobs.running()
            abort_registered()
            jobs.stop(JOIN_S)
            s = load_state()
            recover_restarts(s, restarts, lambda: True)
            restarts.clear()
            for job in running:
                if job.kind == "ticket" and job.db and job.tid:
                    set_status(job.db, job.tid, "open")
                remove_run(s, job.id)
            save_state(s)
        if interrupted:
            raise SystemExit(130)
        if failed_exit:
            raise SystemExit(1)
    finally:
        try:
            jobs.stop(JOIN_S)
        finally:
            _flush_bd_calls()
            beads.set_counting(False)  # the next run starts without this run's counts
            try:
                progress.uninstall()
            finally:
                try:
                    pool.uninstall()
                finally:
                    pool.uninstall_pool()
            release()
