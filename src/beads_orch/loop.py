"""The main loop: work-package sync, human-task notices, picking and dispatching tickets."""

from __future__ import annotations

import atexit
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


def _pid_alive(pid: int) -> bool:
    """Return True if the process is still running."""
    if sys.platform == "win32":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        ERROR_INVALID_PARAMETER = 87
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            # ERROR_ACCESS_DENIED (5): process exists but we can't query it → alive
            # ERROR_INVALID_PARAMETER (87): PID does not exist → dead
            return ctypes.windll.kernel32.GetLastError() != ERROR_INVALID_PARAMETER
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return code.value == STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True  # EPERM: process exists but we cannot signal it


def _acquire_lock(path):
    """Acquire the instance lock file at *path*; return a release callable.

    On success the lock is registered with atexit so it is removed even on
    abnormal exit.  Raises SystemExit(2) when another instance is running or
    the existing lock names a different host.
    """
    this_pid = os.getpid()
    this_host = socket.gethostname()
    payload = json.dumps(
        {"pid": this_pid, "host": this_host, "start": time.strftime("%Y-%m-%dT%H:%M:%S")}
    ).encode()
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    path.parent.mkdir(parents=True, exist_ok=True)

    def _release():
        try:
            path.unlink()
        except FileNotFoundError:
            pass

    while True:
        try:
            fd = os.open(str(path), flags)
        except FileExistsError:
            try:
                lock = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise SystemExit(2) from None
            lock_pid = lock.get("pid")
            lock_host = lock.get("host", "")
            lock_start = lock.get("start", "?")
            if lock_host != this_host or not isinstance(lock_pid, int):
                log(f"orch already running on {lock_host}: PID {lock_pid}, started {lock_start}")
                raise SystemExit(2) from None
            if _pid_alive(lock_pid):
                log(f"orch already running on {lock_host}: PID {lock_pid}, started {lock_start}")
                raise SystemExit(2) from None
            # Single-winner stale takeover (REQ-7).  The atomic rename is our claim;
            # then GATE the takeover on the moved file being the exact stale lock we
            # observed (same dead PID, host and start).  A concurrent winner may have
            # recreated a live lock in its place, so our os.replace would have moved
            # the winner's live lock aside -- restore it and exit 2, never clobber.
            claim_path = path.parent / f"orch.lock.{this_pid}.tmp"
            try:
                os.replace(str(path), str(claim_path))
            except (FileNotFoundError, OSError):
                continue
            try:
                try:
                    claimed = json.loads(claim_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    claimed = {}
                if (
                    claimed.get("pid") == lock_pid
                    and claimed.get("host") == lock_host
                    and claimed.get("start") == lock_start
                ):
                    # Diagnostic: emit to stderr so the caller's stdout is not
                    # polluted before it can signal a successful acquisition.
                    print(
                        f"[orch {time.strftime('%H:%M:%S')}] stale lock from dead PID"
                        f" {lock_pid} (started {lock_start}); taking over",
                        file=sys.stderr,
                        flush=True,
                    )
                else:
                    # A concurrent winner's live lock was moved aside by our rename, so
                    # orch.lock is transiently empty.  Restore it FAIL-CLOSED: put the
                    # moved-aside lock back only into an EMPTY slot (O_CREAT|O_EXCL),
                    # never an unconditional os.replace.  If a fresh cold-started lock
                    # already occupies the slot, discard our moved-aside copy and exit 2
                    # against that live lock -- never clobber it (REQ-7, R-7).
                    try:
                        rfd = os.open(str(path), flags)
                    except FileExistsError:
                        pass  # a fresh cold starter won the empty slot; do not clobber
                    else:
                        try:
                            os.write(rfd, claim_path.read_bytes())
                        finally:
                            os.close(rfd)
                    try:
                        live = json.loads(path.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        live = claimed
                    log(
                        f"orch already running on {live.get('host', '')}:"
                        f" PID {live.get('pid')}, started {live.get('start', '?')}"
                    )
                    raise SystemExit(2) from None
            finally:
                try:
                    claim_path.unlink()
                except FileNotFoundError:
                    pass
            continue
        else:
            atexit.register(_release)
            try:
                os.write(fd, payload)
            finally:
                os.close(fd)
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
    from .kinds import needs_human

    release = _acquire_lock(C.data / "orch.lock")
    try:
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
