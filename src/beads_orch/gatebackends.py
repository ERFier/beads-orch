"""Gate backend interfaces and bounded reading of untrusted backend results."""

from __future__ import annotations

import math
import re
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import hooks
from .util import log

_ID_OK = re.compile(r"[A-Za-z0-9_./:\[\]-]{1,200}")
_STEP_NAME = re.compile(r"[A-Za-z0-9_.:/ -]{1,80}")
_EXTRA_FINGERPRINT = re.compile(r"[A-Za-z0-9._:-]{0,128}")
_STATUSES = ("pass", "fail", "env", "timeout", "unavailable")
_STEP_STATUSES = ("pass", "fail", "skip", "env", "timeout")

hooks.register_feature(
    hooks.Feature(
        "gate-backends",
        since="0.46",
        keys=("repos.*.gate_backends", "repos.*.gate_backend_options"),
        docs="docs/extending.md",
        summary="pluggable gate backends per stage",
        applies=lambda cfg: any(name != "shell" for name in hooks.GATE_BACKENDS),
        configured=lambda cfg: hooks.has_key(cfg.raw, "repos.*.gate_backends"),
    )
)


@dataclass(frozen=True)
class Step:
    name: str
    status: str
    duration_s: float | None
    cache_hit: bool


@dataclass(frozen=True)
class Result:
    status: str
    steps: tuple[Step, ...] = ()
    junit: tuple[str, ...] = ()
    failed_tests: tuple[str, ...] = ()
    output: str = ""
    extra_fingerprint: str = ""


@dataclass(frozen=True)
class Request:
    repo: str
    worktree: str
    tree: str
    commit: str
    stage: str
    selector: str
    check: str
    setup: str
    changed: tuple[str, ...] | None
    report_dir: str
    env: Mapping[str, str]
    timeout_s: float
    resources: Mapping[str, int | None]
    run_dir: str
    options: Mapping[str, Any]
    rerun_tests: tuple[str, ...] = ()


class Backend:
    kind: str
    definition: tuple[str, ...] = ()

    def __init__(self, options: Mapping[str, Any]) -> None:
        self.options = options

    def available(self) -> str | None:
        return None

    def fingerprint(self, request: Request) -> str:
        return ""


class LocalBackend(Backend, ABC):
    kind = "local"

    @abstractmethod
    def argv(self, request: Request) -> list[str]:
        """Return the argument list orch should execute."""

    @abstractmethod
    def parse(self, request: Request, rc: int | None, output: str) -> dict:
        """Return result data for orch to validate."""


class RemoteBackend(Backend, ABC):
    kind = "remote"

    @abstractmethod
    def submit(self, request: Request) -> str:
        """Submit this commit and return its handle."""

    @abstractmethod
    def poll(self, handle: str) -> dict | None:
        """Return result data, or None while queued or running."""


def check_argv(value: object) -> list[str]:
    """Reject anything other than a non-empty list of strings."""
    if not isinstance(value, list) or not value or not all(isinstance(x, str) for x in value):
        raise ValueError("gate backend argv must be a non-empty list of strings")
    return value


def _dropped(key: str) -> None:
    log(f"gate: backend result: dropped {key}")


def _items(raw: dict, key: str, limit: int) -> list:
    value = raw.get(key, [])
    if not isinstance(value, list):
        _dropped(key)
        return []
    if len(value) > limit:
        _dropped(key)
    return value[:limit]


def read_result(raw: object, report_dir: str) -> Result:
    """Read known result fields only, discarding unsafe values without logging content."""
    if not isinstance(raw, dict):
        _dropped("status")
        return Result("env")
    status = raw.get("status")
    if not isinstance(status, str) or status not in _STATUSES:
        _dropped("status")
        status = "env"

    steps = []
    for step in _items(raw, "steps", 50):
        if not isinstance(step, dict):
            _dropped("steps")
            continue
        name, state = step.get("name"), step.get("status")
        duration, cache = step.get("duration_s"), step.get("cache_hit", False)
        if (
            not isinstance(name, str)
            or not _STEP_NAME.fullmatch(name)
            or not isinstance(state, str)
            or state not in _STEP_STATUSES
            or not isinstance(cache, bool)
        ):
            _dropped("steps")
            continue
        if duration is not None and (
            isinstance(duration, bool)
            or not isinstance(duration, (int, float))
            or not 0 <= duration <= 10**6
            or not math.isfinite(duration)
        ):
            _dropped("steps")
            duration = None
        steps.append(Step(name, state, duration, cache))

    junit = []
    root = Path(report_dir).resolve() if report_dir else None
    for path in _items(raw, "junit", 16):
        resolved = None
        if root is not None and isinstance(path, str):
            try:
                candidate = Path(path).resolve()
                if candidate.is_relative_to(root) and candidate.is_file():
                    resolved = str(candidate)
            except (OSError, ValueError, RuntimeError):
                pass
        if resolved is None:
            _dropped("junit")
        else:
            junit.append(resolved)

    failed_tests = []
    for test in _items(raw, "failed_tests", 10):
        if isinstance(test, str) and _ID_OK.fullmatch(test) and not test.startswith("-"):
            failed_tests.append(test)
        else:
            _dropped("failed_tests")

    output = raw.get("output", "")
    if not isinstance(output, str):
        _dropped("output")
        output = ""
    encoded = output.encode("utf-8", errors="replace")
    if len(encoded) > 64 * 1024:
        _dropped("output")
        output = encoded[-64 * 1024 :].decode("utf-8", errors="ignore")
    extra = raw.get("extra_fingerprint", "")
    if not isinstance(extra, str) or not _EXTRA_FINGERPRINT.fullmatch(extra):
        _dropped("extra_fingerprint")
        extra = ""
    return Result(status, tuple(steps), tuple(junit), tuple(failed_tests), output, extra)
