"""The state lock (`state.lock` in the data directory): one writer of orch's state at a time.

A lock file opened with O_CREAT|O_EXCL; a waiter retries for up to 10 s and steals a lock whose
file is older than 30 s.
"""

from __future__ import annotations

import contextlib
import json
import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from ..core.text import clean_reason
from . import util
from .config import C
from .util import log


def _acquire_lock(lock_path: Path | str) -> int:
    """Open lock_path with O_CREAT|O_EXCL; retry ≤ 10 s; steal when mtime > 30 s."""
    deadline = time.monotonic() + 10.0
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    while True:
        try:
            return os.open(lock_path, flags, 0o600)
        except FileExistsError:
            try:
                age = time.time() - os.stat(lock_path).st_mtime
            except FileNotFoundError:
                continue
            if age > 30.0:
                # Atomic steal: os.rename gives exactly one concurrent caller ownership.
                # The loser gets OSError and falls through to retry normally, preventing
                # the check-remove-open race where two callers could both acquire the lock.
                steal_tmp = str(lock_path) + f".stealing.{os.getpid()}"
                try:
                    os.rename(lock_path, steal_tmp)
                except OSError:
                    continue
                try:
                    os.remove(steal_tmp)
                except FileNotFoundError:
                    pass
                log(f"state: stealing stale lock ({age:.0f}s old)")
                continue
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Could not acquire {lock_path} within 10 s") from None
            time.sleep(0.05)


def _release_lock(lock_path: Path | str, fd: int) -> None:
    try:
        os.close(fd)
    except OSError:
        pass
    try:
        os.remove(lock_path)
    except FileNotFoundError:
        pass


@contextlib.contextmanager
def state_lock() -> Iterator[None]:
    """Hold the state lock (`state.lock`) for the body; TimeoutError after 10 s."""
    C.data.mkdir(parents=True, exist_ok=True)
    lock_path = C.data / "state.lock"
    fd = _acquire_lock(lock_path)
    try:
        yield
    finally:
        _release_lock(lock_path, fd)


def _read_state_doc(who: str) -> dict:
    """The one reader of state.json: {} when missing; RuntimeError when unreadable or no object."""
    try:
        doc = json.loads(C.state_file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise RuntimeError(
            f"{who}: cannot read {C.state_file.name}: {clean_reason(str(exc))}"
        ) from None
    if not isinstance(doc, dict):
        raise RuntimeError(f"{who}: cannot read {C.state_file.name}: expected an object")
    return doc


def _write_state_doc(doc: dict) -> None:
    """The one writer of state.json: temp file, then atomic replace."""
    util.atomic_write(C.state_file, json.dumps(doc, indent=2, ensure_ascii=False))


def rewrite_state(fn: Callable[[dict], dict], who: str) -> None:
    """Under the state lock: read and validate the disk document, write what `fn(disk)` returns.

    The public read-modify-write of state.json: `fn` gets the current disk document and returns
    the whole document to write, so concurrent writers never lose each other's sections. A
    missing file reads as {}; an unreadable one raises RuntimeError naming `who` and leaves the
    file as it is.
    """
    with state_lock():
        _write_state_doc(fn(_read_state_doc(who)))


_rewrite_state = rewrite_state


def take_remote_run(db: str, backend: str, cap: int, today: str) -> bool:
    """Count one remote submit of `backend` in `db` for UTC day `today`; False at the cap.

    Reads and writes `remote_runs[db][backend] = {"day", "count"}` in one state lock hold, so the
    count is on disk before the submit (ADR-0079 Decision 7). A malformed entry counts as 0 and
    is rewritten, a new day resets the count, and the write keeps today's entries only.
    """
    allowed = False

    def update(disk: dict) -> dict:
        nonlocal allowed
        old = disk.get("remote_runs")
        runs: dict[str, dict] = {}
        for repo, per in (old if isinstance(old, dict) else {}).items():
            if not isinstance(per, dict):
                continue
            for name, entry in per.items():
                if isinstance(entry, dict) and entry.get("day") == today:
                    runs.setdefault(repo, {})[name] = entry
        entry = runs.get(db, {}).get(backend)
        count = entry.get("count") if entry is not None else 0
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            count = 0
        allowed = count < cap
        if allowed:
            count += 1
        runs.setdefault(db, {})[backend] = {"day": today, "count": count}
        disk["remote_runs"] = runs
        return disk

    _rewrite_state(update, "remote runs")
    return allowed
