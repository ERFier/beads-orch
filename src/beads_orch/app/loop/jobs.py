"""The loop's pool jobs.

Moved from `loop` in legacy-dissolution P2-12.
"""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Callable
from datetime import UTC, datetime

from ...adapters.agents import InstallChanged
from ...adapters.beads.bd import (
    set_status,
)
from ...adapters.notify import event as notify_event
from ...platform.config import (
    C,
)
from ...platform.hooks import KINDS
from ...platform.util import log, utc_z
from ...store.state import (
    add_plan_hold,
    add_run,
    current_job,
    load_state,
    remove_run,
    save_state,
)
from ...store.tickets import tickets as ticket_repo
from .. import (
    pool,
    propagation,
    ticketflow,
)
from ..pipeline import release as pipeline_release
from ..pipeline import run as pipeline
from ..shared import adopt
from .common import STALL_PASSES
from .housekeeping import _summarize_waiting
from .merges import _merge_queue


def _kind_arg(restart) -> tuple:
    """The kind of a restart as an extra argument; nothing for the change pipeline."""
    return () if restart.kind is pipeline.CHANGE else (restart.kind,)


def _run_ticket_fn(db: str, i: dict, role: str, new: bool, job: pool.Job) -> str | None:
    return _run_ticket_job(db, i, role, job.id, new=new)


def _run_ticket_job(db: str, i: dict, role: str, job_id: str, *, new: bool = False) -> str | None:
    """Run one ticket's processor with its own state copy; "install-changed" means stop the loop.

    The `runs` entry exists from the start of the job to its end (ADR-0046). A
    KeyboardInterrupt propagates after the entry is removed; the caller reopens the ticket.
    """
    from ..kinds.common import needs_human

    s = load_state()
    failed = False
    try:
        # Inside the try so a second interrupt right after the entry is written still removes it.
        add_run(
            s,
            job_id,
            {
                "kind": "ticket",
                "db": db,
                "tid": i["id"],
                "pid": os.getpid(),
                "started": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "merging": None,
                **({"new": True} if new else {}),
            },
        )
        hold_kind = C.roles[role].get("kind")
        if hold_kind in ("plan", "replan"):
            # the tickets this run creates wait until its result is applied (psvkl)
            from ..kinds.plan import plan_hold_anchors

            add_plan_hold(s, db, i["id"], utc_z(), plan_hold_anchors(db, i["id"], hold_kind))
        save_state(s)
        current_job.set(job_id)
        rc = C.roles[role]
        proc = KINDS.get(rc.get("kind", ""))
        if not proc:
            needs_human(db, i["id"], f"no processor for kind {rc.get('kind')!r}", i.get("title"))
        else:
            adopt(s, db, i)
            if rc.get("kind") == "work":
                # only a unit at `start` or `needs-human` is selected; a unit at `dispatch` or
                # `implement` continues the work of that node (design Decision 4)
                held = ticket_repo(s).ticket(db, i["id"])
                if held.node == "closed":
                    # a ticket reopened after a no-change close is worked again like a new one
                    held = ticket_repo(s).put(held.evolve(node="start"))
                if (held.node or "start") in ("start", "needs-human") and (
                    ticketflow.fire(db, i["id"], "selected", state=s) is None
                ):
                    return None  # refused and held: no work
            proc(db, i, role, rc, s)
    except InstallChanged as e:
        set_status(db, i["id"], "open")
        log(str(e))
        needs_human(db, i["id"], str(e), i.get("title"))
        return "install-changed"
    except subprocess.CalledProcessError as e:
        log(f"{i['id']}: error in {e.cmd}: {e.stderr}")
        needs_human(db, i["id"], "dispatcher error, see log", i.get("title"))
    except Exception:
        failed = True  # the entry stays: the next start recovers the ticket (ADR-0046 Decision 9)
        raise
    finally:
        current_job.set(None)
        # Save the job's own copy: the processor's changes are only persisted here, and
        # save_state merges per entry, so the removal does not clobber other jobs.
        if not failed:
            remove_run(s, job_id)
        save_state(s)
    return None


def _run_merge_job(db: str, target: str, rows: list[dict], job: pool.Job) -> None:
    """Merge one (repo, target) queue with its own state copy."""
    s = load_state()
    try:
        add_run(
            s,
            job.id,
            {
                "kind": "merge",
                "db": db,
                "pid": os.getpid(),
                "started": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "merging": None,
            },
        )
        save_state(s)
        current_job.set(job.id)
        _merge_queue(s, db, target, rows)
    finally:
        current_job.set(None)
        remove_run(s, job.id)
        save_state(s)


def _run_summary_job(
    stop: Callable[[], bool], halt: Callable[[], None], held: bool, job: pool.Job
) -> None:
    s = load_state()
    try:
        add_run(
            s,
            job.id,
            {
                "kind": "summary",
                "pid": os.getpid(),
                "started": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "merging": None,
            },
        )
        save_state(s)
        _summarize_waiting(s, stop, halt, held=held)
    finally:
        remove_run(s, job.id)
        save_state(s)


def _apply_flags(s) -> None:
    """Apply the flag-propagation requests; an error is logged, never raised (REQ-668)."""
    try:
        propagation.apply(s)
    except Exception as ex:  # noqa: BLE001 - flag propagation never stops the loop
        log(f"flags: pass failed: {type(ex).__name__}")


def _file_follow_ups(s) -> None:
    """File and version the follow-up requests of this pass; an error is logged, never raised."""
    try:
        save_state(s)  # adopt the requests the subscriber wrote
        pipeline_release.follow_ups(s)
        save_state(s)
    except Exception as ex:  # noqa: BLE001 - follow-ups never stop the loop
        log(f"follow-up: pass failed: {type(ex).__name__}")


def _run_pipeline_job(
    db: str,
    now: datetime,
    started_at: datetime,
    halt: Callable[[], None],
    stopping: Callable[[], bool],
    job: pool.Job,
) -> pipeline.Restart | None:
    s = load_state()
    try:
        add_run(
            s,
            job.id,
            {
                "kind": "pipeline",
                "db": db,
                "pid": os.getpid(),
                "started": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "merging": None,
            },
        )
        save_state(s)
        pipeline.note_tick(s, db, datetime.now(UTC))
        return pipeline.tick_repo(
            s,
            db,
            now,
            started_at=started_at,
            halt=halt,
            stopping=stopping,
            cheap_only=job.kind == "pipeline",
        )
    finally:
        remove_run(s, job.id)
        save_state(s)


class RefusalWatch:
    """Show why a dispatchable ticket does not start; log once per change of reason, and warn
    and notify once when it lasts STALL_PASSES passes with no job running."""

    def __init__(self, running: Callable[[], bool]) -> None:
        self._running = running
        self.reason: str | None = None
        self.passes = 0
        self.warned = False

    def note(self, path, tid: str | None, reason: str | None) -> None:
        if reason is None:
            if self.reason is not None:
                log("dispatch: starting work again")
            self.reason, self.passes, self.warned = None, 0, False
            pool.write_refusal(path, None)
            return
        if reason != self.reason:
            self.reason, self.passes, self.warned = reason, 0, False
            log(f"dispatch: {tid or 'a ticket'} not started: {reason}")
        if self._running():  # another job works: the reason is shown, the watchdog waits
            self.passes, self.warned = 0, False
            pool.write_refusal(path, {"ticket": tid, "reason": reason, "passes": 0})
            return
        self.passes += 1
        pool.write_refusal(path, {"ticket": tid, "reason": reason, "passes": self.passes})
        if self.passes >= STALL_PASSES and not self.warned:
            self.warned = True
            text = (
                f"{tid or 'a ticket'} is dispatchable but did not start for {self.passes} passes "
                f"with no job running: {reason}"
            )
            log(f"WARNING dispatch: {text}")
            notify_event("message", text, subject="dispatch-stalled", title="orch stalled")
