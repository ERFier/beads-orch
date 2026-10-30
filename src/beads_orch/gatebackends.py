"""Gate backend interfaces and bounded reading of untrusted backend results."""

from __future__ import annotations

import math
import os
import re
import subprocess
import tempfile
import time
from abc import ABC, abstractmethod
from collections.abc import Mapping
from contextlib import nullcontext
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, NamedTuple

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


@hooks.gate_backend("shell", builtin=True)
class ShellBackend(LocalBackend):
    """Today's gate: the ticket's command in the configured gate shell (ADR-0079 Decision 3)."""

    def argv(self, request: Request) -> list[str]:
        from . import gitops

        if not (request.setup or request.check):
            return [*gitops.C.gate_shell, request.selector]
        fd, status = tempfile.mkstemp(prefix="orch-gate-status-", dir=request.run_dir or None)
        os.close(fd)
        env: Any = request.env  # the runner's own dict, so the status path reaches the process
        env["ORCH_GATE_STATUS"] = status
        script = gitops.gate_script(request.setup, request.selector, request.check)
        return [*gitops.C.gate_shell, script]

    def parse(self, request: Request, rc: int | None, output: str) -> dict:
        from . import gitops
        from .failures import classify_gate

        if rc is None:
            return {"status": "timeout", "steps": [_step("command", "timeout")], "output": output}
        if rc == 0:
            return {"status": "pass", "steps": [_step("command", "pass")], "output": output}
        status = request.env.get("ORCH_GATE_STATUS", "")
        word = gitops._status_word(status) if status else ""
        if request.setup and word == "setup":
            name, state, kind = "setup", "env", "env"
        elif request.check and word == "check":
            name, state, kind = "check", "fail", "fail"
        else:
            env = classify_gate(rc, output, shell=gitops.C.gate_shell[0]) == "env"
            name, state, kind = "command", "env" if env else "fail", "env" if env else "fail"
        return {
            "status": kind,
            "steps": [_step(name, state)],
            "failed_tests": gitops.gate_test_ids(output),
            "output": output,
        }


def _step(name: str, status: str) -> dict:
    return {"name": name, "status": status, "duration_s": None, "cache_hit": False}


class LocalRun(NamedTuple):
    rc: int | None
    output: str
    setup_failed: bool
    check_failed: bool
    word: str  # the status word of a failed run, "" when none


def run_local(
    backend: LocalBackend,
    request: Request,
    *,
    db: str,
    stage: str,
    ticket: str,
    profile: bool = True,
) -> LocalRun:
    """Run one local backend's argv as a gate process (the process part of `_gate_once`)."""
    from . import gitops, journal, pool, progress, schedule
    from .util import temp_env

    gitops._gate_readings.value = None
    gitops._gate_profile.value = None
    gitops._gate_started.value = None
    run_dir = gitops.make_run_temp(gitops.run_root(), "gate")
    status = ""
    try:
        extra = dict(request.env) | temp_env(run_dir)
        act = schedule.current() if profile else schedule.Active()
        gitops._gate_profile.value = (
            act.gate_workers,
            act.nice or 0,
            gitops._safe(schedule.usable_cpus),
        )
        if act.gate_workers is not None:
            extra["ORCH_GATE_WORKERS"] = str(act.gate_workers)
        request = replace(request, env=extra, run_dir="" if run_dir is None else str(run_dir))
        argv = backend.argv(request)
        status = extra.get("ORCH_GATE_STATUS", "")
        if not isinstance(backend, ShellBackend):
            argv = check_argv(argv)
        admitted = (
            pool.admit(
                gitops.pool_need(stage, db, "", gate=True), label=f"{ticket or db}: {stage} gate"
            )
            if stage
            else nullcontext()
        )
        shown = (
            progress.phase(
                ticket or db,
                f"{stage} gate",
                expect=progress.estimate("gate", db, {"stage": stage, "outcome": "passed"}),
                announce=False,
            )
            if stage
            else nullcontext()
        )
        with admitted, shown:
            gitops._gate_started.value = (journal.now(), time.monotonic())
            r = gitops.sh(
                argv,
                cwd=request.worktree,
                check=False,
                timeout=request.timeout_s,
                group=True,
                extra_env=extra or None,
                nice=act.nice,
            )
        gitops._gate_readings.value = (
            getattr(r, "peak_rss_mb", None),
            getattr(r, "cpu_s", None),
        )
        word = gitops._status_word(status) if status and r.returncode else ""
        setup_failed = bool(request.setup) and word == "setup"
        check_failed = bool(request.check) and word == "check"
    except subprocess.TimeoutExpired as e:
        gitops._gate_readings.value = (getattr(e, "peak_rss_mb", None), None)
        return LocalRun(
            None, gitops._as_text(e.stdout) + gitops._as_text(e.stderr), False, False, ""
        )
    finally:
        try:
            if status:
                gitops._remove_status(status)
        finally:
            gitops.remove_run_temp(run_dir)
    return LocalRun(r.returncode, r.stdout + r.stderr, setup_failed, check_failed, word)
