"""Failure classifiers for gate runs and agent runs.

REQ-6 security model: decide only from exit status and the first non-empty
output line against fixed anchored patterns — never a whole-output scan.
Agent output decisions also come from a strategy's anchored patterns (ADR-0015).
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass
from datetime import datetime


@functools.lru_cache(maxsize=16)
def _shell_env_re(shell: str) -> re.Pattern[str]:
    name = re.split(r"[/\\]", shell)[-1]
    if name.lower().endswith(".exe"):
        name = name[:-4]
    return re.compile(
        r"^(.*/)?" + re.escape(name) + r"(\.exe)?: (line \d+: )?.*: "
        r"(No such file or directory|command not found|Permission denied)$"
    )


_USAGE_ERROR_RE = re.compile(
    r"unexpected argument"
    r"|unrecognized (?:option|argument)"
    r"|unknown (?:option|flag)"
    r"|^usage:",
    re.IGNORECASE,
)


def _first_nonempty(text: str) -> str:
    for line in text.splitlines():
        stripped = line.rstrip()
        if stripped:
            return stripped
    return ""


def classify_gate(
    returncode: int, output: str, shell: str = "bash", setup_failed: bool = False
) -> str:
    if setup_failed:
        return "env"
    if returncode in (126, 127):
        return "env"
    if _shell_env_re(shell).match(_first_nonempty(output)):
        return "env"
    return "code"


def classify_agent(
    exc: object,
    returncode: int,
    has_result: bool,
    stderr: str,
    seconds: float,
    *,
    result_error: str | None = None,
    failure: Failure | None = None,
    question_open: bool = False,
    timed_out: bool = False,
    worktree_changed: bool = False,
) -> str:
    """The class by the seven-step order of ADR-0015 Decision 1; with a readable result
    "agent" as today (callers use the result)."""
    tool = isinstance(exc, OSError)
    if has_result:
        return "tool" if tool else "agent"
    if not tool and returncode != 0 and seconds < 60:
        first = _first_nonempty(stderr)
        tool = bool(first and _USAGE_ERROR_RE.search(first))
    if result_error is not None:
        return "protocol"
    if failure is not None:
        return failure.cls
    if tool:
        return "tool"
    if question_open:
        return "agent"
    if (returncode == 0 and not timed_out) or (timed_out and worktree_changed):
        return "unfinished"
    return "agent"


@dataclass(frozen=True)
class Failure:
    cls: str  # "quota" | "network"
    detail: str  # matched line, sanitised and capped (Decision 2)
    until: datetime | None = None  # quota: parsed reset time (aware, UTC), else None
