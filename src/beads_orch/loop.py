"""The main loop: work-package sync, human-task notices, picking and dispatching tickets."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time

from . import archive, kinds, specs  # noqa: F401 - register the built-in kinds
from .beads import bd_close, issue, label_rm, labels, open_issues, ready, role_of
from .config import C, all_dbs, key, level_of
from .gitops import ensure_excludes
from .hooks import KINDS, load_plugins
from .notify import notify
from .state import load_state, save_state
from .util import log

HOLD_LABELS = {"awaiting-review", "needs-human", "ready-to-merge", "awaiting-repo"}

# Windows: lock a byte far beyond the JSON content so the payload at offset 0 is readable.
_LOCK_OFFSET = 1 << 20


def _acquire_lock(path):
    """Acquire a non-blocking OS file lock at *path*; return an idempotent release callable.

    The file descriptor stays open for the life of the run (msvcrt on Windows, flock on
    POSIX). Raises SystemExit(2) when another instance holds the lock. The release callable
    never unlinks the file.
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


def sync_work_packages(s):
    """A system work package is done when no open ticket remains below its repo epic."""
    for sys_tid, wp in list(s["wps"].items()):
        prefix = wp["epic"] + "."
        if any(x["id"].startswith(prefix) for x in open_issues(wp["db"])):
            continue
        bd_close(wp["db"], wp["epic"], "All tickets done")
        label_rm(C.system, sys_tid, "awaiting-repo")
        bd_close(C.system, sys_tid, f"Done in {wp['db']} (epic {wp['epic']})")
        del s["wps"][sys_tid]
        log(f"{sys_tid}: work package finished in {wp['db']}")


def notify_human_tasks(s):
    for db in all_dbs():
        for r in ready(db):
            if (
                "human-task" in (r.get("labels") or labels(issue(db, r["id"])))
                and key(db, r["id"]) not in s["notified"]
            ):
                notify(
                    f"{r['id']} ({db}): {r.get('title', '')}\nClose it with bd when done.",
                    "Task for you",
                )
                s["notified"].append(key(db, r["id"]))


def next_ticket():
    for db in all_dbs():
        for r in ready(db):
            i = issue(db, r["id"])
            if i.get("status", "open") != "open" or HOLD_LABELS & set(labels(i)):
                continue
            role = role_of(i)
            if role in C.roles and C.roles[role].get("level", "repo") == level_of(db):
                return db, i, role
    return None, None, None


def run(once=False, max_tickets=None):
    from . import preflight
    from .kinds import needs_human

    release = _acquire_lock(C.data / "orch.lock")
    try:
        preflight.check(C)
        load_plugins()
        ensure_excludes()
        done = 0
        while max_tickets is None or done < max_tickets:
            s = load_state()
            sync_work_packages(s)
            specs.sync_specs(s)
            notify_human_tasks(s)
            save_state(s)
            db, i, role = next_ticket()
            if not i:
                if once:
                    break
                time.sleep(C.general.get("poll_s", 30))
                continue
            rc = C.roles[role]
            proc = KINDS.get(rc.get("kind", ""))
            try:
                if not proc:
                    needs_human(db, i["id"], f"no processor for kind {rc.get('kind')!r}")
                else:
                    proc(db, i, role, rc, s)
            except subprocess.CalledProcessError as e:
                log(f"{i['id']}: error in {e.cmd}: {e.stderr}")
                needs_human(db, i["id"], "dispatcher error, see log")
            save_state(s)
            done += 1
    finally:
        release()
