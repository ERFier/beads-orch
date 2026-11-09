"""The debt service: detector contract, candidate text frame and cap plan (ADR-0166).

Pure: standard library only, no process, no file, no `bd`, no git (ADR-0119). A detector
reports findings over data it is given; this module decides which findings become tickets
this pass (`plan`, REQ-717) and renders the text of a candidate ticket (`candidate_text`,
REQ-715). Everything taken from the journal (test names, phase names, gate commands) is data:
it appears only inside the JSON block, never as a line of instructions.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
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
