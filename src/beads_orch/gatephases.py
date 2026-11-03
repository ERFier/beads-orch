"""Bounded, untrusted gate phase lines and orch-stamped journal entries (ADR-0108)."""

from __future__ import annotations

import os
import re
import stat
import time
from collections.abc import Callable, Iterable
from datetime import datetime

from . import journal, util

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
