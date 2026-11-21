"""The instance lock and the recovery of runs a crash or restart left.

Moved from `loop` in legacy-dissolution P2-12.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Mapping
from datetime import datetime

from ...adapters.beads.bd import (
    HOLD_LABELS,
    issue,
    label_add,
    labels,
    open_issues,
    role_of,
)
from ...core.units import PendingReview
from ...platform.config import (
    C,
    all_dbs,
)
from ...platform.instance import INSTANCE_RE, instance_id
from ...platform.util import log
from ...store.state import (
    save_state,
)
from ...store.tickets import tickets as ticket_repo
from ..pipeline import run as pipeline
from .common import _LOCK_OFFSET
from .jobs import _kind_arg
from .order import _full


def _pid_alive(pid: int) -> bool:
    """Return True if a process with *pid* is still running."""
    if sys.platform == "win32":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        exit_code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return exit_code.value == 259  # STILL_ACTIVE
    else:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True  # process exists but we lack permission to signal it


def _orphaned_in_progress(skip_tid=None, open_by_db=None):
    """Return (db, tid) pairs for in_progress tickets with a role: label and no hold label."""
    skip = {skip_tid} if isinstance(skip_tid, str) else set(skip_tid or ())
    result = []
    for db in all_dbs():
        rows = open_by_db[db] if open_by_db and db in open_by_db else open_issues(db)
        for i in rows:
            if i.get("status") != "in_progress":
                continue
            i_labels = set(labels(i))
            if not any(lb.startswith("role:") for lb in i_labels):
                continue
            if HOLD_LABELS & i_labels:
                continue
            if i["id"] in skip:
                continue
            result.append((db, i["id"]))
    return result


def _claimed_in_progress(open_by_db=None):
    """Return (db, issue, assignee) for in_progress tickets claimed by an `orch-<id>` instance."""
    result = []
    for db in all_dbs():
        rows = open_by_db[db] if open_by_db and db in open_by_db else open_issues(db)
        for i in rows:
            who = i.get("assignee") or ""
            if i.get("status") == "in_progress" and INSTANCE_RE.match(who):
                result.append((db, i, who))
    return result


def _acquire_lock(path):
    """Acquire a non-blocking OS file lock at *path*; return an idempotent release callable.

    The file descriptor stays open for the life of the run (msvcrt on Windows, flock on
    POSIX). Raises SystemExit(2) when another instance holds the lock. The release callable
    clears the holder record but never unlinks the file.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_RDWR | os.O_CREAT
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    fd = os.open(str(path), flags, 0o644)

    # Read any existing content before locking (leftover-holder detection on success only).
    try:
        os.lseek(fd, 0, 0)
        prev = json.loads(os.read(fd, 4096).decode())
    except (OSError, ValueError):
        prev = {}

    # Acquire the lock non-blocking; on failure log the holder and exit 2.
    if sys.platform == "win32":
        import errno
        import msvcrt

        os.lseek(fd, _LOCK_OFFSET, 0)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EDEADLK):
                try:
                    os.lseek(fd, 0, 0)
                    held = json.loads(os.read(fd, 4096).decode())
                except (OSError, ValueError):
                    held = {}
                log(
                    f"orch already running: PID {held.get('pid', 'unknown')},"
                    f" host {held.get('host', 'unknown')},"
                    f" started {held.get('start', 'unknown')}"
                )
                os.close(fd)
                raise SystemExit(2) from None
            os.close(fd)
            raise
    else:
        import fcntl

        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            try:
                os.lseek(fd, 0, 0)
                held = json.loads(os.read(fd, 4096).decode())
            except (OSError, ValueError):
                held = {}
            log(
                f"orch already running: PID {held.get('pid', 'unknown')},"
                f" host {held.get('host', 'unknown')},"
                f" started {held.get('start', 'unknown')}"
            )
            os.close(fd)
            raise SystemExit(2) from None

    # Log a leftover previous holder if the file named a different PID.
    if isinstance(prev.get("pid"), int) and prev["pid"] != os.getpid():
        log(
            f"previous run (PID {prev['pid']}, started {prev.get('start', '?')})"
            " ended without cleanup"
        )

    # Truncate, seek to 0, and write {pid, host, start}.
    os.ftruncate(fd, 0)
    os.lseek(fd, 0, 0)
    os.write(
        fd,
        json.dumps(
            {
                "pid": os.getpid(),
                "host": socket.gethostname(),
                "start": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }
        ).encode(),
    )

    released = [False]

    def _release() -> None:
        if released[0]:
            return
        released[0] = True
        # Clear the holder record (keep the file, REQ-7) so the next start sees a clean exit.
        try:
            os.ftruncate(fd, 0)
        except OSError:
            pass
        if sys.platform == "win32":
            import msvcrt as _msvcrt

            try:
                os.lseek(fd, _LOCK_OFFSET, 0)
                _msvcrt.locking(fd, _msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        try:
            os.close(fd)
        except OSError:
            pass

    return _release


def _exec_restart(s, restart, release, stopping=lambda: False, rest=()):
    """Re-execute orch (ADR-0026 Decision 7); returns the lock release when the exec failed.

    `rest` are the restart requests collected in the same pass. When the exec returns without
    replacing the process, they share the outcome of the first: all are cancelled after a stop,
    all go back to `restart-self` with the same failure hold after an exec failure.
    """
    argv = restart.argv
    if stopping():
        _recover_restarts(s, [restart, *rest], None)
        return release
    log(f"{restart.kind.prefix} {restart.db}: restarting orch ({' '.join(argv)})")
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except (OSError, ValueError):
            pass
    release()
    try:
        if sys.platform == "win32":
            subprocess.Popen(argv)
            raise SystemExit(0)
        os.execv(sys.executable, argv)  # noqa: S606 - fixed argv, no shell
    except OSError as ex:
        release = _acquire_lock(C.data / "orch.lock")
        _recover_restarts(s, [restart, *rest], ex)
        return release
    return release


def _recover_restarts(s, restarts, failure: OSError | None = None) -> None:
    """Cancel every restart (`failure` None) or send each back to `restart-self`, held."""
    for restart in restarts:
        if failure is None:
            pipeline.restart_cancelled(s, restart.db, *_kind_arg(restart))
        else:
            pipeline.restart_failed(s, restart.db, failure, *_kind_arg(restart))


def recover_restarts(s, restarts, stopping=lambda: False) -> None:
    """Recover collected restarts that were not executed because the exec of another returned.

    On a stop each is cancelled (`restart-self` stays current); otherwise each goes back to
    `restart-self` with the failure hold, so no pending flag or restart mark outlives them.
    """
    for restart in restarts:
        if stopping():
            pipeline.restart_cancelled(s, restart.db, *_kind_arg(restart))
        else:
            ex = OSError("another restart failed to exec first")
            pipeline.restart_failed(s, restart.db, ex, *_kind_arg(restart))


def _progress_mark(db: str, tid: str, i: dict, s: dict) -> str:
    """What a handler can change on a ticket: status, labels and orch's entry (attempts, ...)."""
    rec = ticket_repo(s).get(db, tid)
    entry = rec.to_unit().data if rec is not None else None
    return json.dumps(
        [i.get("status"), sorted(labels(i)), entry],
        sort_keys=True,
        default=lambda o: dict(o) if isinstance(o, Mapping) else str(o),
        ensure_ascii=True,
    )


def _unchanged(pending: tuple[str, str, str], ready_by_db: dict, s: dict) -> bool:
    """True when the ticket of the last dispatch is still ready with the same progress mark.

    Uses the fresh ready rows, so it costs no extra bd call (`_full` reads only a thin row).
    """
    db, tid, before = pending
    row = next((r for r in ready_by_db.get(db, []) if r.get("id") == tid), None)
    if row is None:
        return False  # closed, held or otherwise no longer ready: it moved on
    try:
        return _progress_mark(db, tid, _full(db, row), s) == before
    except Exception as e:  # noqa: BLE001 - the guard must never stop the loop
        log(f"{tid}: progress check failed: {type(e).__name__}")
        return False


def _created_after(row: dict, started: str | None) -> bool:
    """False only when the row's `created_at` is known and older than the run's start."""
    try:
        begun = time.mktime(time.strptime(str(started), "%Y-%m-%dT%H:%M:%S"))
        made = datetime.fromisoformat(str(row.get("created_at")).replace("Z", "+00:00"))
    except (ValueError, OverflowError):
        return True  # a missing or unreadable time cannot disprove the other checks
    return made.timestamp() >= begun - 1


def _orphan_reviews(db: str, tid: str, pending: PendingReview | dict, s: dict) -> list[str]:
    """Open reviews the killed run of `tid` created before its review request was saved.

    The run died after `bd create` of the review (or after the hold label) and before the state
    save, so the review is unknown to the state and the ticket would wait for it forever
    (beads-orch-m6ll). `pending` is the request recorded before the create. A candidate carries
    the recorded title, the review label and role, its description starts with the recorded
    head, it was created since the request, and it is not mapped to another ticket. Placement
    (child or ADR-0041 fallback) and shared metadata play no part. A failing `bd list` or
    `bd show` raises: that is not proof of no orphan, and the caller keeps the run marker so the
    next start retries.
    """
    if isinstance(pending, dict):
        pending = PendingReview(
            str(pending.get("title")),
            str(pending.get("role")),
            str(pending.get("desc")),
            str(pending.get("started")),
        )
    found = []
    repo = ticket_repo(s)
    for row in open_issues(db):
        rid = row.get("id")
        if not isinstance(rid, str) or row.get("title") != pending.title:
            continue
        mapped = repo.review(db, rid)
        if mapped is not None and mapped.review_of != tid:
            continue
        full = issue(db, rid)  # list rows can omit fields (ADR-0082)
        lbls = labels(full)
        if (
            full.get("status", "open") != "closed"
            and full.get("title") == pending.title
            and "review" in lbls
            and role_of(full) == pending.role
            and not HOLD_LABELS & set(lbls)
            and str(full.get("description") or "").startswith(pending.desc)
            and _created_after(full, pending.started)
        ):
            found.append(rid)
    return found


def _recover_review(db: str, tid: str, entry: dict, s: dict) -> bool | None:
    """Adopt the review a killed run of `tid` left. True: adopted; False: none; None: ambiguous.

    The pending record stays until the hold label is written: a crash or a failed label write
    before that leaves it for the next start, and repeating the adoption is harmless.
    """
    repo = ticket_repo(s)
    pending = repo.pending_review(db, tid)
    if pending is None:
        return False
    found = _orphan_reviews(db, tid, pending, s)
    if len(found) > 1:
        log(f"{tid}: several candidate reviews ({', '.join(found)}); none adopted")
        return None
    if not found:
        repo.clear_pending_review(db, tid)
        save_state(s)
        return False
    rid = found[0]
    repo.link_review(db, rid, tid)
    save_state(s)
    label_add(db, tid, "awaiting-review")
    repo.clear_pending_review(db, tid)
    held = repo.ticket(db, tid)
    if held is not None and held.node == "attempt-gate":
        # the run died inside the request-review effect: the unit is at its review node
        repo.put(held.evolve(node="review"))
    save_state(s)
    log(f"recovered interrupted run: {tid}, adopted review {rid}")
    # the adopted review is a review unit at `start` (its record has no node yet)
    return True


def _interrupted_tickets(
    stale: list[tuple[str, dict]], claimed: list[tuple[str, dict, str]]
) -> list[tuple[str, str]]:
    """The tickets an interrupted run left that a merge may have finished (REQ-656 migration)."""
    out: list[tuple[str, str]] = []
    for _, entry in stale:
        db, tid = entry.get("db"), entry.get("tid")
        if not (isinstance(db, str) and isinstance(tid, str) and tid and db):
            continue
        if not HOLD_LABELS & set(labels(issue(db, tid))):
            out.append((db, tid))
    mine = instance_id()
    for cdb, ci, who in claimed:
        if who == mine and not HOLD_LABELS & set(labels(ci)) and (cdb, ci["id"]) not in out:
            out.append((cdb, ci["id"]))
    return out
