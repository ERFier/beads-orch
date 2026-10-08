"""Failure classifiers for gate runs and agent runs.

REQ-6 security model: decide only from exit status and the first non-empty
output line against fixed anchored patterns — never a whole-output scan.
"""

from __future__ import annotations

import re

_BASH_ENV_RE = re.compile(
    r"^(.*/)?bash(\.exe)?: (line \d+: )?.*: "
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


def classify_gate(returncode: int, output: str) -> str:
    if returncode in (126, 127):
        return "env"
    if _BASH_ENV_RE.match(_first_nonempty(output)):
        return "env"
    return "code"


def classify_agent(
    exc: object,
    returncode: int,
    has_result: bool,
    stderr: str,
    seconds: float,
) -> str:
    if isinstance(exc, OSError):
        return "tool"
    if returncode != 0 and not has_result and seconds < 60:
        first = _first_nonempty(stderr)
        if first and _USAGE_ERROR_RE.search(first):
            return "tool"
    return "agent"
