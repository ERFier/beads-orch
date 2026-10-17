"""Run journal: append-only writer and tolerant reader of `runs.jsonl` (ADR-0022)."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

from .config import C
from .state import state_lock
from .util import log

SCHEMA_VERSION = 1
FILE_NAME = "runs.jsonl"
_MAX_LINE = 2**20
_TYPES = ("agent", "gate")


def path() -> Path:
    return C.data / FILE_NAME


def enabled() -> bool:
    return C.general.get("journal", True) is True


def now() -> datetime:
    return datetime.now(UTC)


def iso(t: datetime) -> str:
    return t.astimezone(UTC).isoformat(timespec="seconds")


def append(entry: dict) -> bool:
    """Append one entry as a JSON line; never raises. False when skipped or failed."""
    if not enabled():
        return False
    try:
        line = (
            json.dumps(
                {"v": SCHEMA_VERSION, **entry},
                ensure_ascii=True,
                separators=(",", ":"),
                allow_nan=False,
            )
            + "\n"
        ).encode("ascii")
        C.data.mkdir(parents=True, exist_ok=True)
        with state_lock():
            fd = os.open(path(), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                view = memoryview(line)
                while view:
                    view = view[os.write(fd, view) :]
            finally:
                os.close(fd)
    except (OSError, TimeoutError, ValueError) as e:
        log(f"journal: write failed: {type(e).__name__}")
        return False
    return True


def read(p: Path | None = None) -> list[dict]:
    """Valid journal entries in file order; skips bad lines, [] when missing; never raises."""
    p = p or path()
    out: list[dict] = []
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            while True:
                line = f.readline(_MAX_LINE + 1)
                if not line:
                    break
                if len(line) > _MAX_LINE:
                    while line and not line.endswith("\n"):
                        line = f.readline(_MAX_LINE + 1)
                    continue
                try:
                    v = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(v, dict):
                    continue
                ver = v.get("v")
                if type(ver) is not int or ver != SCHEMA_VERSION:
                    continue
                if v.get("type") not in _TYPES:
                    continue
                out.append(v)
    except OSError:
        pass
    return out
