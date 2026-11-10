"""The state lock (`state.lock` in the data directory): one writer of orch's state at a time.

A lock file opened with O_CREAT|O_EXCL; a waiter retries for up to 10 s and steals a lock whose
file is older than 30 s.
"""

from __future__ import annotations

import contextlib
import os
import time
from collections.abc import Iterator
from pathlib import Path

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
