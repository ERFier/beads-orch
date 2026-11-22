"""Bounded, untrusted gate phase lines and orch-stamped journal entries (ADR-0108)."""

from __future__ import annotations

import os
import re
import stat
import time
from collections.abc import Callable, Iterable
from datetime import datetime

from ..platform import journal, util

MAX_BYTES = 64 * 1024
MAX_PHASES = 50
_LINE = re.compile(r"(begin|end) ([A-Za-z0-9_.:/-]{1,80})(?: ([0-9]+))?")
Stamp = tuple[datetime, float]
StampedLine = tuple[str, datetime, float]


def parse_line(text: str) -> tuple[str, str, int | None] | None:
    """Accept only a phase marker, never shell syntax or arbitrary fields."""
    match = _LINE.fullmatch(text)
    if match is None:
        return None
    action, name, code = match.groups()
    if action == "begin":
        return (action, name, None) if code is None else None
    if code is None:
        return None
    code = code.lstrip("0") or "0"
    if len(code) > 3 or int(code) > 255:
        return None
    return action, name, int(code)


def default_clock() -> Stamp:
    return journal.now(), time.monotonic()


class Reader:
    """Read new complete lines without following links or blocking on a FIFO."""

    def __init__(self, path: str | os.PathLike, clock: Callable[[], Stamp] = default_clock) -> None:
        self.path = path
        self.clock = clock
        self._offset = 0
        self._partial = b""

    def read(self, stamp: Stamp | None = None) -> list[StampedLine]:
        if self._offset >= MAX_BYTES:
            return []
        try:
            fd = os.open(
                self.path,
                os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0),
            )
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    return []
                os.lseek(fd, self._offset, os.SEEK_SET)
                data = os.read(fd, MAX_BYTES - self._offset)
            finally:
                os.close(fd)
        except OSError:
            return []
        self._offset += len(data)
        parts = (self._partial + data).split(b"\n")
        self._partial = parts.pop()
        if not parts:
            return []
        wall, mono = self.clock() if stamp is None else stamp
        return [(line.decode("utf-8", errors="replace"), wall, mono) for line in parts]


RERUN_BOUND_FLOOR_S = 60  # a rerun is never stopped for its estimate before this many seconds

QUIET_CPU_PER_S = 0.01  # growth below 1 % of one CPU counts as no activity (ADR-0108 D7)
# with no new output and no new phase line, growth below 25 % of one CPU is a hang too: a hung
# xdist run still ticks at ~2 % per worker (ADR-0108 D7, beads-orch-tyxhq)
QUIET_CPU_NO_PROGRESS_PER_S = 0.25


class HangWatch:
    """End a gate whose process group used (almost) no CPU for `idle_s` seconds (REQ-539)."""

    def __init__(
        self,
        idle_s: int,
        factor: float,
        estimate: float | None,
        started: float,
        scan: Callable[[], dict[int, float] | None],
        clock: Callable[[], float] = time.monotonic,
        *,
        rerun: bool = False,
        progress: Callable[[], int] | None = None,
    ) -> None:
        self.rerun = rerun
        self.progress = progress
        self.idle_s = idle_s
        self.factor = factor
        self.estimate = estimate
        self.started = started
        self.scan = scan
        self.clock = clock
        self.idle_max_s: int | None = None
        self._off = idle_s <= 0
        self._prev: dict[int, float] | None = None
        self._total = 0.0
        self._samples: list[tuple[float, float, int]] = []
        self._quiet_since: float | None = None
        self._last: tuple[float, float] | None = None

    def check(self) -> None:
        if self._off:
            return
        if self.rerun and self.estimate:
            # a rerun runs the failed tests only: busy or not, it stays within a bound of its
            # estimate, else it is hung (ADR-0108 D7, 210c)
            ran = self.clock() - self.started
            if ran > max(RERUN_BOUND_FLOOR_S, self.factor * self.estimate):
                raise util.GateHung("gate", self.idle_s, idle_s=0, after_s=int(ran))
        cpu = self.scan()
        if cpu is None:
            # a failed scan turns the check off for the run (ADR-0108 D7): timeout_s decides
            self._off = True
            return
        if not cpu:
            # no live process in the group: the gate has ended (util.sh checks once more after
            # the exit), and a group that is gone is not idle
            return
        now = self.clock()
        if self._prev is not None:
            for pid, value in cpu.items():
                before = self._prev.get(pid)
                # a pid seen before with less CPU than stored is a new process reusing it
                grown = value if before is None or value < before else value - before
                self._total += grown
        self._prev = cpu
        if self.idle_max_s is None:
            self.idle_max_s = 0
        if self._last is not None:
            dt = now - self._last[0]
            if dt > 0 and (self._total - self._last[1]) < QUIET_CPU_PER_S * dt:
                if self._quiet_since is None:
                    self._quiet_since = self._last[0]
            else:
                self._quiet_since = None
        else:
            self._quiet_since = None
        self._last = (now, self._total)
        stretch = 0 if self._quiet_since is None else int(now - self._quiet_since)
        self.idle_max_s = max(self.idle_max_s, stretch)
        seen = 0
        if self.progress is not None:
            try:
                seen = int(self.progress())
            except Exception:  # noqa: BLE001 - a measurement never changes a result
                self.progress = None
        self._samples.append((now, self._total, seen))
        while len(self._samples) > 1 and self._samples[1][0] <= now - self.idle_s:
            self._samples.pop(0)
        base_t, base_total, base_seen = self._samples[0]
        if base_t > now - self.idle_s:
            return
        ran = now - self.started
        if self.estimate and ran <= self.factor * self.estimate:
            return
        grown = self._total - base_total
        no_output = self.progress is not None and seen == base_seen
        if grown < QUIET_CPU_PER_S * self.idle_s or (
            no_output and grown < QUIET_CPU_NO_PROGRESS_PER_S * self.idle_s
        ):
            raise util.GateHung(
                "gate", self.idle_s, idle_s=max(stretch, self.idle_s), after_s=int(ran)
            )


class Phases:
    """Keep the first phases in begin order, closing at the next marker or gate end."""

    def __init__(self) -> None:
        self.dropped = 0
        self._phases: list[dict] = []
        self._open: tuple[str, datetime, float] | None = None
        self._logged = False

    def _close(self, end: Stamp, rc: int | None) -> None:
        if self._open is None:
            return
        name, wall, mono = self._open
        self._phases.append(
            {
                "name": name,
                "start": journal.iso(wall),
                "end": journal.iso(end[0]),
                "duration_s": round(end[1] - mono, 1),
                "rc": rc,
            }
        )
        self._open = None

    def apply(self, lines: Iterable[StampedLine]) -> None:
        for text, wall, mono in lines:
            parsed = parse_line(text)
            if parsed is None:
                self.dropped += 1
                continue
            action, name, rc = parsed
            if action == "begin":
                self._close((wall, mono), None)
                if len(self._phases) >= MAX_PHASES:
                    self.dropped += 1
                else:
                    self._open = name, wall, mono
            elif self._open is not None and self._open[0] == name:
                self._close((wall, mono), rc)
            else:
                self.dropped += 1

    def finish(self, end: Stamp, rc: int | None) -> list[dict] | None:
        self._close(end, rc)
        return self._phases or None

    def log_dropped(self, label: str) -> None:
        if self.dropped and not self._logged:
            util.log(f"{label}: gate phases: dropped {self.dropped} lines")
            self._logged = True
