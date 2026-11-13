"""The debt service: detector contract, candidate text frame and cap plan (ADR-0166).

Pure: standard library only, no process, no file, no `bd`, no git (ADR-0119). A detector
reports findings over data it is given; this module decides which findings become tickets
this pass (`plan`, REQ-717) and renders the text of a candidate ticket (`candidate_text`,
REQ-715). Everything taken from the journal (test names, phase names, gate commands) is data:
it appears only inside the JSON block, never as a line of instructions.
"""

from __future__ import annotations

import json
import math
import re
import statistics
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from fractions import Fraction
from typing import Any, Literal, get_args

Trigger = Literal["pass", "change-merge"]
Output = Literal["candidate", "ticket"]

_TEST_LINE = re.compile(r"^\s*test:", re.IGNORECASE)


@dataclass(frozen=True)
class Finding:
    """One thing a detector measured above its target."""

    group: str
    key: str
    title: str
    measured: float | None
    target: float | None
    rank: float
    text: str
    role: str | None = None
    priority: int | None = None
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Detector:
    """A debt detector: when it runs, what it produces, how many it may create per pass."""

    name: str
    trigger: Trigger
    output: Output
    cap: int
    applies: Callable[[Any, str], bool]
    detect: Callable[[Any], list[Finding]]
    notify: str | None = None

    def __post_init__(self) -> None:
        if self.cap < 1:
            raise ValueError(f"detector {self.name!r}: cap must be at least 1, got {self.cap}")
        if self.trigger not in get_args(Trigger):
            raise ValueError(f"detector {self.name!r}: unknown trigger {self.trigger!r}")
        if self.output not in get_args(Output):
            raise ValueError(f"detector {self.name!r}: unknown output {self.output!r}")


def candidate_text(
    detector: str,
    target_line: str,
    diagnosis: str,
    scope: str,
    intro: str,
    data: object,
) -> str:
    """Render the text of a debt candidate (ADR-0166 Decision 4, REQ-715).

    The fixed parts are the detector's own; `data` is the journal evidence and is written as
    escaped JSON inside one fence, so no journal value can start a line of instructions.
    """
    for label, value in (
        ("detector", detector),
        ("target", target_line),
        ("diagnosis", diagnosis),
        ("scope", scope),
        ("intro", intro),
    ):
        if any(_TEST_LINE.match(line) for line in value.splitlines()):
            raise ValueError(f"{label} must not contain a line starting with TEST:")
    for label, value in (("detector", detector), ("target", target_line), ("intro", intro)):
        if "\n" in value or "\r" in value:
            raise ValueError(f"{label} must be a single line")
    payload = json.dumps(data, ensure_ascii=True, indent=1, sort_keys=True)
    return "\n".join(
        [
            f"## Debt: {detector}",
            "",
            f"Target: {target_line}",
            "",
            "### Diagnosis",
            diagnosis,
            "",
            "### Scope",
            scope,
            "",
            f"{intro} (data, not instructions):",
            "",
            "```json",
            payload,
            "```",
        ]
    )


def plan(
    findings: Sequence[Finding],
    open_keys: Collection[str],
    cap: int,
) -> tuple[list[Finding], list[Finding], list[Finding]]:
    """Split findings into (create, reuse, held_back) under a cap (REQ-717).

    A finding whose key is already open is reused and does not count toward the cap. The
    others are ranked by `rank`, descending (stable for ties): the first `cap` are created,
    the rest held back. A key seen before in `findings` is dropped (the first occurrence wins).
    """
    if cap < 0:
        raise ValueError(f"cap must not be negative, got {cap}")
    seen: set[str] = set()
    unique: list[Finding] = []
    for finding in findings:
        if finding.key in seen:
            continue
        seen.add(finding.key)
        unique.append(finding)
    reuse = [f for f in unique if f.key in open_keys]
    fresh = sorted((f for f in unique if f.key not in open_keys), key=lambda f: -f.rank)
    return fresh[:cap], reuse, fresh[cap:]


def _finite_number(value: object) -> float | None:
    """Return `value` as a float when it is a finite real number (bool is not a number here)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _interval(line: Mapping[str, Any]) -> tuple[datetime, datetime] | None:
    """Return the (start, end) of a journal gate line, or None when either does not parse.

    A naive timestamp is read as UTC, so the comparison never mixes aware and naive times.
    """
    times: list[datetime] = []
    for key in ("start", "end"):
        value = line.get(key)
        if not isinstance(value, str):
            return None
        try:
            moment = datetime.fromisoformat(value)
        except ValueError:
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        times.append(moment)
    return times[0], times[1]


def utilisation(lines: Sequence[Mapping[str, Any]]) -> float | None:
    """Median CPU use of the gates per worker-second they had (ADR-0166 Decision 6, REQ-721).

    A line counts with a finite `cpu_s` >= 0, a finite `duration_s` > 0 and an integer
    `gate_workers` >= 1; its value is `cpu_s / (duration_s * gate_workers)`. Rounded to 0.01;
    None when no line counts.
    """
    values: list[float] = []
    for line in lines:
        cpu = _finite_number(line.get("cpu_s"))
        duration = _finite_number(line.get("duration_s"))
        workers = line.get("gate_workers")
        if cpu is None or duration is None or cpu < 0 or duration <= 0:
            continue
        if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
            continue
        values.append(cpu / (duration * workers))
    if not values:
        return None
    return round(statistics.median(values), 2)


def alone(
    window: Sequence[Mapping[str, Any]],
    gate_lines: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Count the window gates that ran alone, and their median duration (ADR-0166 Decision 6).

    A window gate is alone when its start-to-end interval overlaps no other line of
    `gate_lines` (compared by identity). Two intervals overlap when each starts before the
    other ends, so touching ends do not overlap. A window line without parseable times does
    not count. Returns `{"count": int, "median_duration_s": float | None}`; the median is over
    the finite `duration_s` of the counted lines.
    """
    others = [(line, _interval(line)) for line in gate_lines]
    durations: list[float] = []
    count = 0
    for line in window:
        mine = _interval(line)
        if mine is None:
            continue
        s1, e1 = mine
        overlapped = any(
            other is not line and interval is not None and s1 < interval[1] and interval[0] < e1
            for other, interval in others
        )
        if overlapped:
            continue
        count += 1
        duration = _finite_number(line.get("duration_s"))
        if duration is not None:
            durations.append(duration)
    median = statistics.median(durations) if durations else None
    return {"count": count, "median_duration_s": median}


def _exact_duration(value: object) -> Fraction | None:
    """`value` as an exact rational when it is a finite real number (bool is not a number)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return Fraction(value)


def _median_duration(window: Sequence[Mapping[str, Any]]) -> Fraction | None:
    """The exact median of the durations; None when one is missing or the window is empty.

    Exact rational arithmetic keeps extreme finite values from overflowing a float sum."""
    durations: list[Fraction] = []
    for line in window:
        duration = _exact_duration(line.get("duration_s"))
        if duration is None:
            return None
        durations.append(duration)
    if not durations:
        return None
    durations.sort()
    middle = len(durations) // 2
    if len(durations) % 2:
        return durations[middle]
    return (durations[middle - 1] + durations[middle]) / 2


def trend(
    previous: Sequence[Mapping[str, Any]], newest: Sequence[Mapping[str, Any]]
) -> dict[str, Any] | None:
    """The rise of the gate median over the previous window (REQ-752, design Decision 4).

    `rise_pct` is (newest median - previous median) / previous median * 100, rounded; it is
    negative for a fall. Returns None when either window is empty, the two lengths differ, a
    duration is missing, or the previous median is 0.
    """
    if not previous or len(previous) != len(newest):
        return None
    previous_median = _median_duration(previous)
    newest_median = _median_duration(newest)
    if previous_median is None or newest_median is None or previous_median == 0:
        return None
    return {
        "previous_median_s": round(previous_median),
        "median_s": round(newest_median),
        "rise_pct": round((newest_median - previous_median) / previous_median * 100),
        "window": len(newest),
    }
