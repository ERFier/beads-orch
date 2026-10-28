"""Best-effort phase progress, journal estimates and local activity publication."""

from __future__ import annotations

import json
import math
import os
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from statistics import median

from . import flow, journal, pool, util
from .util import log

HEARTBEAT_S = 300


@dataclass
class Phase:
    """One thread's open phase, measured with wall and monotonic clocks."""

    subject: str
    what: str
    depth: int
    since: datetime
    started: float
    expect: float | None
    last_line: float


_phases: dict[int, list[Phase]] = {}
_lock = threading.Lock()
_write_lock = threading.Lock()
_path: Path | None = None
_last_text: str | None = None
_estimates: pool.Estimates | None = None
_warned: set[str] = set()


def _warn(message: str, exc: Exception) -> None:
    """Report an instrumentation failure once, even if the logger itself fails."""
    with _lock:
        if message in _warned:
            return
        _warned.add(message)
    try:
        log(f"progress: {message}: {type(exc).__name__}")
    except Exception:  # noqa: BLE001, S110 - diagnostics must not interrupt work
        pass


@contextmanager
def phase(
    subject: str, what: str, *, expect: float | None = None, announce: bool = True
) -> Iterator[None]:
    """Track a phase without allowing instrumentation failures to stop its body."""
    entry = None
    ident = threading.get_ident()
    try:
        started = time.monotonic()
        entry = Phase(
            flow.one_line(subject),
            flow.one_line(what),
            0,
            datetime.now().astimezone(),
            started,
            expect,
            started,
        )
        with _lock:
            stack = _phases.setdefault(ident, [])
            entry.depth = len(stack)
            stack.append(entry)
        _write_activity()
        if announce:
            suffix = f" (usually {journal.duration_text(expect)})" if expect is not None else ""
            log(f"{entry.subject}: {entry.what} started{suffix}")
    except Exception as exc:  # noqa: BLE001 - progress is never a job failure
        _warn("phase failed", exc)
    try:
        yield
    finally:
        try:
            with _lock:
                stack = _phases.get(ident, [])
                if entry is not None:
                    stack[:] = [p for p in stack if p is not entry]
                if not stack:
                    _phases.pop(ident, None)
            _write_activity()
        except Exception as exc:  # noqa: BLE001 - preserve the body's outcome
            _warn("phase failed", exc)


def beat(now: float | None = None) -> None:
    """Log a heartbeat for each thread's innermost phase when it is due."""
    try:
        now = time.monotonic() if now is None else now
        with _lock:
            due = [
                stack[-1]
                for stack in _phases.values()
                if stack and now - stack[-1].last_line >= HEARTBEAT_S
            ]
            for entry in due:
                entry.last_line = now
        for entry in due:
            usual = (
                f"usually {journal.duration_text(entry.expect)}"
                if entry.expect is not None
                else "no estimate"
            )
            log(
                f"{entry.subject}: {entry.what} still running after "
                f"{journal.duration_text(now - entry.started)} "
                f"(since {entry.since:%H:%M:%S}, {usual})"
            )
    except Exception as exc:  # noqa: BLE001 - scheduler must keep running
        _warn("heartbeat failed", exc)


def expected(
    lines: Iterable[dict], *, type: str, repo: str, match: Mapping[str, object]
) -> float | None:
    """Return the median of the last ten valid matching durations, with three required."""
    samples: list[float] = []
    for line in reversed(list(lines)):
        if line.get("type") != type or line.get("repo") != repo:
            continue
        if any(line.get(key) != value for key, value in match.items()):
            continue
        duration = line.get("duration_s")
        if isinstance(duration, bool) or not isinstance(duration, (int, float)):
            continue
        try:
            if not math.isfinite(duration) or duration <= 0:
                continue
            samples.append(float(duration))
        except OverflowError:
            continue
        if len(samples) == 10:
            break
    return median(samples) if len(samples) >= 3 else None


def estimate(type: str, repo: str, match: Mapping[str, object]) -> float | None:
    """Estimate from the shared journal cache, or return None when unavailable."""
    global _estimates
    try:
        if not journal.enabled():
            return None
        path = journal.path()
        if _estimates is None or _estimates.path != path:
            _estimates = pool.Estimates(path)
        return expected(_estimates.lines(), type=type, repo=repo, match=match)
    except Exception:  # noqa: BLE001 - a missing estimate must not stop a phase
        return None


def _write_activity() -> None:
    """Serialize writers separately from registry edits, publishing the latest snapshot."""
    global _last_text
    try:
        with _write_lock:
            path = _path
            if path is None:
                return
            with _lock:
                snapshot = [p for stack in _phases.values() for p in stack]
            rows = [
                dict(
                    subject=p.subject,
                    what=p.what,
                    depth=p.depth,
                    since=p.since.isoformat(),
                    expect_s=p.expect,
                )
                for p in snapshot
            ]
            text = json.dumps(dict(v=1, pid=os.getpid(), phases=rows), indent=2) + "\n"
            if text == _last_text:
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=path.parent, delete=False
                ) as f:
                    temp = Path(f.name)
                    f.write(text)
                os.replace(temp, path)
                _last_text = text
            finally:
                if temp is not None:
                    temp.unlink(missing_ok=True)
    except Exception as exc:  # noqa: BLE001 - activity is best effort
        _warn("activity file not written", exc)


def install(path: Path) -> None:
    """Enable activity publication and write the initial snapshot."""
    global _path, _last_text
    with _write_lock:
        _path, _last_text = path, None
    _write_activity()


def uninstall() -> None:
    """Disable activity publication and remove the installed file."""
    global _path, _last_text
    try:
        with _write_lock:
            path = _path
            _path, _last_text = None, None
            if path is not None:
                path.unlink(missing_ok=True)
    except Exception as exc:  # noqa: BLE001 - shutdown must continue
        _warn("activity file not written", exc)


def read_activity(path: Path, *, alive: Callable[[int], bool] = util.pid_alive) -> list[dict]:
    """Read activity only from a valid version-one document naming a live process."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("v") != 1:
            return []
        pid = data.get("pid")
        if isinstance(pid, bool) or not isinstance(pid, int) or not alive(pid):
            return []
        rows = data.get("phases")
        return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
    except Exception:  # noqa: BLE001 - status must survive stale or corrupt activity
        return []
