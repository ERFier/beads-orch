"""Gate backend interfaces and bounded reading of untrusted backend results."""

from __future__ import annotations

import math
import os
import re
import subprocess
import tempfile
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, NamedTuple

from ..core.admission import rule_work
from ..platform import hooks
from ..platform.util import log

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
        docs="docs/guide/how/gate.md, docs/extending.md",
        summary="pluggable gate backends per stage",
        applies=lambda cfg: any(name != "shell" for name in hooks.GATE_BACKENDS),
        configured=lambda cfg: hooks.has_key(cfg.raw, "repos.*.gate_backends"),
    ),
    module=__name__,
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
    rules: tuple[str, ...] = ()  # the gate rules that chose the command (admission key)
    light: bool = False  # every selected rule declares `light = true` (admission, sm5bo.6)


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
        from ..platform import config
        from . import gate as gate_adapter

        if not (request.setup or request.check):
            return [*config.C.gate_shell, request.selector]
        fd, status = tempfile.mkstemp(prefix="orch-gate-status-", dir=request.run_dir or None)
        os.close(fd)
        env: Any = request.env  # the runner's own dict, so the status path reaches the process
        env["ORCH_GATE_STATUS"] = status
        script = gate_adapter.gate_script(request.setup, request.selector, request.check)
        return [*config.C.gate_shell, script]

    def parse(self, request: Request, rc: int | None, output: str) -> dict:
        from ..core.failures import classify_gate
        from ..platform import config
        from . import gate as gate_adapter

        if rc is None:
            return {"status": "timeout", "steps": [_step("command", "timeout")], "output": output}
        if rc == 0:
            return {"status": "pass", "steps": [_step("command", "pass")], "output": output}
        status = request.env.get("ORCH_GATE_STATUS", "")
        word = gate_adapter.status_word(status) if status else ""
        if request.setup and word == "setup":
            name, state, kind = "setup", "env", "env"
        elif request.check and word == "check":
            name, state, kind = "check", "fail", "fail"
        else:
            env = classify_gate(rc, output, shell=config.C.gate_shell[0]) == "env"
            name, state, kind = "command", "env" if env else "fail", "env" if env else "fail"
        return {
            "status": kind,
            "steps": [_step(name, state)],
            "failed_tests": gate_adapter._gate_test_ids(output),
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


#: (stage, db, ticket) -> the admission context of a gate run; `app.pool` binds it on import
#: (an adapter may not import app, legacy-dissolution P2-9).
_gate_admission: Callable[[str, str, str], AbstractContextManager[Any]] | None = None
_unbound_logged = False


def bind_gate_admission(fn: Callable[[str, str, str], AbstractContextManager[Any]]) -> None:
    """Bind the pool's gate admission that `run_local` waits for (ADR-0046 D3)."""
    global _gate_admission
    _gate_admission = fn


def _admit_gate(
    stage: str, db: str, ticket: str, light: bool = False
) -> AbstractContextManager[Any]:
    """The bound gate admission; unbound, the gate starts at once and that is logged once."""
    global _unbound_logged
    if _gate_admission is None:
        if not _unbound_logged:
            _unbound_logged = True
            log("gate: no admission bound (app.pool not imported); gates start at once")
        return nullcontext()
    if light:  # passed only when declared, so a binding without the parameter still works
        return _gate_admission(stage, db, ticket, light=True)  # type: ignore[call-arg]
    return _gate_admission(stage, db, ticket)


def _admit(stage: str, db: str, ticket: str, light: bool) -> AbstractContextManager[Any]:
    return _admit_gate(stage, db, ticket, True) if light else _admit_gate(stage, db, ticket)


def run_local(
    backend: LocalBackend,
    request: Request,
    *,
    db: str,
    stage: str,
    ticket: str,
    profile: bool = True,
) -> LocalRun:
    """Run one local backend's argv as a gate process (the process part of `stage_run`)."""
    from ..platform import config, journal, progress, schedule, util
    from ..platform.util import TERM_ENV, temp_env
    from . import gate as gate_adapter
    from . import gatephases

    gate_adapter.gate_readings.value = None
    gate_adapter.gate_hang.value = None
    gate_adapter.gate_profile.value = None
    gate_adapter.gate_started.value = None
    gate_adapter.gate_admission.value = None
    run_dir = util.make_run_temp(gate_adapter.run_root(), "gate")
    status = ""
    reader: gatephases.Reader | None = None
    phases = gatephases.Phases()
    hang: gatephases.HangWatch | None = None
    hung: tuple[int, int] | None = None
    peak_rss_mb = cpu_s = None
    rc: int | None = None
    try:
        extra = dict(request.env) | temp_env(run_dir) | TERM_ENV
        if run_dir is not None:
            phase_file = run_dir / "phases"
            try:
                os.close(os.open(phase_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            except OSError as e:
                log(f"gate phase file not created: {e}")
            else:
                extra["ORCH_GATE_PHASES"] = str(phase_file)
                reader = gatephases.Reader(phase_file)
        act = schedule.current() if profile else schedule.Active()
        gate_adapter.gate_profile.value = (
            act.gate_workers,
            act.nice or 0,
            gate_adapter.safe(schedule.usable_cpus),
        )
        if act.gate_workers is not None:
            extra["ORCH_GATE_WORKERS"] = str(act.gate_workers)
        request = replace(request, env=extra, run_dir="" if run_dir is None else str(run_dir))
        argv = backend.argv(request)
        status = extra.get("ORCH_GATE_STATUS", "")
        if not isinstance(backend, ShellBackend):
            argv = check_argv(argv)
        admitted = _admit(stage, db, ticket, request.light) if stage else nullcontext()
        expect = (
            progress.estimate("gate", db, {"stage": stage, "outcome": "passed"}) if stage else None
        )
        shown = (
            progress.phase(ticket or db, f"{stage} gate", expect=expect, announce=False)
            if stage
            else nullcontext()
        )
        with admitted, shown:
            gate_adapter.gate_started.value = (journal.now(), time.monotonic())
            out_count = util.OutputCount()
            phase_lines = [0]
            hang = gatephases.HangWatch(
                getattr(config.C, "gate_hang_idle_s", config.DEFAULT_GATE_HANG_IDLE_S),
                getattr(config.C, "gate_hang_factor", config.DEFAULT_GATE_HANG_FACTOR),
                expect,
                gate_adapter.gate_started.value[1],
                util.current_group_cpu,
                rerun=stage == "rerun",
                progress=lambda: out_count.n + phase_lines[0],
            )

            def watch() -> None:
                if reader is not None:
                    lines = reader.read()
                    phase_lines[0] += len(lines)
                    phases.apply(lines)
                if hang is not None:
                    hang.check()

            r = util.sh(
                argv,
                cwd=request.worktree,
                check=False,
                timeout=request.timeout_s,
                group=True,
                extra_env=extra or None,
                nice=act.nice,
                watch=watch,
                count=out_count,
            )
        rc = r.returncode
        peak_rss_mb, cpu_s = getattr(r, "peak_rss_mb", None), getattr(r, "cpu_s", None)
        word = gate_adapter.status_word(status) if status and r.returncode else ""
        setup_failed = bool(request.setup) and word == "setup"
        check_failed = bool(request.check) and word == "check"
    except subprocess.TimeoutExpired as e:
        peak_rss_mb = getattr(e, "peak_rss_mb", None)
        if isinstance(e, util.GateHung):
            hung = (e.idle_s, e.after_s)
        return LocalRun(
            None, gate_adapter.as_text(e.stdout) + gate_adapter.as_text(e.stderr), False, False, ""
        )
    finally:
        try:
            if reader is not None:
                end = (journal.now(), time.monotonic())
                try:
                    phases.apply(reader.read(end))
                except Exception as e:  # noqa: BLE001 - a measurement never changes a result
                    log(f"gate phases not read: {type(e).__name__}")
                done = phases.finish(end, rc)
                phases.log_dropped(f"{ticket or db}: {stage or 'gate'}")
            else:
                done = None
            gate_adapter.gate_readings.value = (peak_rss_mb, cpu_s, done)
            gate_adapter.gate_hang.value = (None if hang is None else hang.idle_max_s, hung)
            if status:
                gate_adapter.remove_status(status)
        finally:
            util.remove_run_temp(run_dir)
    return LocalRun(r.returncode, r.stdout + r.stderr, setup_failed, check_failed, word)


class StageResult(NamedTuple):
    """What a stage decided and who decided it (ADR-0079 Decision 4)."""

    result: Result
    backend: str  # the backend whose result ended the stage, else the last one that passed
    flaky: tuple[str, str, tuple[str, ...]] | None  # (backend, first output tail, failed tests)
    extra: str  # the extra fingerprints of the passing backends, joined by "|"


def finding(
    backend: str, selector: str, result: Result, *, ticket: str, stage: str, tail: str
) -> str:
    """Gate failure finding of a non-shell backend (ADR-0079 Decision 9); display text only."""
    step = next((s.name for s in result.steps if s.status == "fail"), "unknown")
    if "failing tests" in step.lower() or "reproduce with" in step.lower():
        step = "unknown"  # a forged name must not steer finding_test_ids (REQ-393)
    named = f" Failing tests: {', '.join(result.failed_tests)}." if result.failed_tests else ""
    again = f"orch gate run {ticket} --stage {stage} --backend {backend}"
    why = result_collection_failure(result)
    cause = f" Collection problem, not a test failure ({why}); no rerun." if why else ""
    head = f"Acceptance gate failed ({backend}: {selector}), step {step}.{cause}{named}"
    return f"{head} Reproduce with: {again}.\n{tail}"


def result_collection_failure(result: Result) -> str:
    """The collection-problem marker of a failed result (its output, else its JUnit files), or
    "". Such a failure is no test failure; a rerun cannot show it again (ny9l)."""
    from . import gate as gate_adapter

    return gate_adapter._collection_failure(result.output) or gate_adapter.files_collection_failure(
        result.junit
    )


def _outcome(status: str) -> str:
    return {"pass": "passed", "fail": "failed", "timeout": "timeout"}.get(status, "env")


def _env_result(output: str = "") -> Result:
    return Result("env", output=output)


def stage_fingerprints(db: str, stage: str, request: Request) -> list[str] | None:
    """`[name1, fp1, name2, fp2, …]` of a stage, or None when reuse must be off for it.

    A backend that is not registered, or whose `fingerprint` raises, disables reuse; it never
    fails the gate (ADR-0079 Decision 5).
    """
    from ..platform import config

    parts: list[str] = []
    for name in config.C.stage_backends(db, stage):
        cls = hooks.GATE_BACKENDS.get(name)
        if cls is None:
            return None
        options = config.C.backend_options(db, name)
        try:
            fp = cls(options).fingerprint(replace(request, options=options))
        except Exception as e:  # noqa: BLE001 - a plugin must not stop the loop
            log(f"gate: backend {name} fingerprint raised {type(e).__name__}")
            return None
        if not isinstance(fp, str):
            log(f"gate: backend {name} fingerprint is not text")
            return None
        parts += [name, fp]
    return parts


def _effective(request: Request) -> str:
    """The complete command a gate runs: the attempt check, then the selector."""
    return f"{request.check} && {request.selector}" if request.check else request.selector


def _run_once(
    db: str,
    name: str,
    backend: Backend,
    request: Request,
    report: Any,
    *,
    ticket: str,
    rerun: bool,
    more: bool,
    shown: str,
    admit: bool = True,
) -> Result:
    """One backend run: process or refusal, the `report` call, never an exception."""
    from ..platform import journal
    from . import gate as gate_adapter

    t0, m0 = journal.now(), time.monotonic()
    result = _env_result()
    local = isinstance(backend, LocalBackend)
    fallback_of: str | None = None
    shown_name = name
    try:
        reason = backend.available()
        if reason is not None:
            log(f"gate: backend {name} unavailable: {reason}")
        else:
            work = {"attempt": "attempt", "release": "release"}.get(request.stage, "merge")
            stage = "rerun" if rerun else rule_work(work, request.rules, _effective(request))
            admitted = stage if admit else ""  # no stage: no admission slot (orch gate run)
            if isinstance(backend, LocalBackend):
                run = run_local(backend, request, db=db, stage=admitted, ticket=ticket)
                result = _read_local(backend, request, run)
            else:
                result, fell_back = run_remote(backend, name, request)
                if fell_back:
                    shell = ShellBackend({})
                    run = run_local(shell, request, db=db, stage=admitted, ticket=ticket)
                    result = _read_local(shell, request, run)
                    local, fallback_of, shown_name = True, name, "shell"
    except Exception as e:  # noqa: BLE001 - a plugin must not stop the loop
        log(f"gate: backend {name} raised {type(e).__name__}")
        result = _env_result()
    if local:
        t0, m0 = gate_adapter.take_started((t0, m0))  # the wait for admission is not run time
    end, seconds = journal.now(), time.monotonic() - m0
    peak_rss_mb, cpu_s, phases = gate_adapter.take_readings() if local else (None, None, None)
    workers, nice, cpus = gate_adapter.take_profile() if local else (None, 0, None)
    idle_max_s, hung = gate_adapter.take_hang() if local else (None, None)
    admission = gate_adapter.take_admission() if local else None
    outcome = _outcome(result.status)
    if outcome != "timeout":
        hung = None
    gate_adapter.gate_hung_seen.value = hung
    try:
        report(
            gate_adapter.GateRun(
                rerun,
                shown,
                t0,
                end,
                seconds,
                outcome,
                more and outcome == "failed",
                peak_rss_mb,
                cpu_s,
                workers,
                nice,
                cpus,
                shown_name,
                [_step_line(s) for s in result.steps],
                fallback_of,
                phases,
                gate_adapter.hang_dict(hung),
                idle_max_s,
                flaky_tests=tuple(request.rerun_tests) if rerun else (),
                admission=admission,
            )
        )
    except Exception as e:  # noqa: BLE001 - a report must not change the gate result
        log(f"gate: report failed: {type(e).__name__}")
    return result


def _sleep(seconds: float) -> None:
    """The one place a remote run waits; tests replace it and count polls."""
    time.sleep(seconds)


def _option(options: Mapping[str, Any], key: str, default: int) -> int:
    value = options.get(key, default)
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def run_remote(backend: Backend, name: str, request: Request) -> tuple[Result, bool]:
    """Run one remote backend for the request's commit (ADR-0079 Decision 7).

    Returns `(result, True)` when the stage must run with `["shell"]` instead (fallback `local`),
    else `(result, False)`. A `pass` is returned only when `poll` gave it for the handle of this
    submit; every fallback gives `env` (`ask`) or `timeout` (`wait`), never `pass`. No admission
    slot is held while waiting; waiting time is counted from `poll_s` per sleep.
    """
    from ..platform import statelock
    from ..platform.journal import now
    from . import gate as gate_adapter

    submit = getattr(backend, "submit", None)
    poll = getattr(backend, "poll", None)
    if not callable(submit) or not callable(poll):
        log(f"gate: backend {name} is not a remote backend")
        return _env_result(), False
    opts = request.options
    poll_s = max(5, min(3600, _option(opts, "poll_s", 30)))
    queue_timeout = _option(opts, "queue_timeout_s", 3600)
    cap = max(0, _option(opts, "max_runs_per_day", 20))
    fallback = opts.get("fallback", "ask")
    if fallback not in ("wait", "local", "ask"):
        fallback = "ask"
    timeout_s = request.timeout_s
    handle: str | None = None

    def fall(why: str) -> tuple[Result, bool]:
        log(f"gate: remote backend {name} {why}; fallback {fallback}")
        if fallback == "local":
            return Result("env"), True
        if fallback == "wait":
            if handle is None:
                return Result("timeout", output=f"remote backend {name} {why}"), False
            return _wait(), False
        return _env_result(f"remote backend {name} {why}"), False

    def _same_commit(result: Result) -> Result:
        # A pass counts only for the submitted commit (REQ-392): HEAD must not have moved.
        if result.status == "pass" and gate_adapter.head(request.worktree) != request.commit:
            log(f"gate: remote backend {name} passed but HEAD moved; no pass")
            return _env_result(f"remote backend {name} passed but HEAD moved while waiting")
        return result

    def _wait() -> Result:
        # Keep polling the same handle until `timeout_s`; every problem only means "not yet".
        waited = 0.0
        while waited < timeout_s:
            _sleep(poll_s)
            waited += poll_s
            try:
                raw = poll(handle)
            except Exception as e:  # noqa: BLE001 - a plugin must not stop the loop
                log(f"gate: remote backend {name} poll raised {type(e).__name__}")
                continue
            if raw is not None:
                result = read_result(raw, request.report_dir)
                if result.status != "unavailable":
                    return _same_commit(result)
        return Result("timeout", output=f"remote backend {name} gave no result in time")

    try:
        head = gate_adapter.head(request.worktree, "HEAD^{tree}")
        tree = gate_adapter.gate_tree(request.worktree)
        if not request.commit or not head or tree != head:
            return fall("has uncommitted changes")
        if not statelock.take_remote_run(request.repo, name, cap, now().strftime("%Y-%m-%d")):
            return fall("reached its daily cap")
        try:
            handle = submit(request)
        except Exception as e:  # noqa: BLE001 - a plugin must not stop the loop
            return fall(f"submit raised {type(e).__name__}")
        if not isinstance(handle, str) or not handle:
            handle = None
            return fall("gave no handle")
        waited = queued = 0.0
        while True:
            try:
                raw = poll(handle)
            except Exception as e:  # noqa: BLE001 - a plugin must not stop the loop
                return fall(f"poll raised {type(e).__name__}")
            if raw is not None:
                result = read_result(raw, request.report_dir)
                if result.status != "unavailable":
                    return _same_commit(result), False
                return fall("is unavailable")
            if queued >= queue_timeout:
                return fall("queue timeout passed")
            if waited >= timeout_s:
                return Result(
                    "timeout", output=f"remote backend {name} gave no result in time"
                ), False
            _sleep(poll_s)
            waited += poll_s
            queued += poll_s
    except Exception as e:  # noqa: BLE001 - never an exception out of the gate
        log(f"gate: backend {name} raised {type(e).__name__}")
        return _env_result(), False


def _step_line(step: Step) -> dict:
    return {
        "name": step.name,
        "status": step.status,
        "duration_s": step.duration_s,
        "cache_hit": step.cache_hit,
    }


def _read_local(backend: LocalBackend, request: Request, run: LocalRun) -> Result:
    try:
        raw = backend.parse(request, run.rc, run.output)
    except Exception:
        if run.rc is None:
            return Result("timeout", output=run.output[-64 * 1024 :])
        raise
    if isinstance(backend, ShellBackend) and isinstance(raw, dict):
        if run.setup_failed:
            raw = {**raw, "status": "env"}
        elif run.check_failed:
            raw = {**raw, "status": "fail"}
    return read_result(raw, request.report_dir)


def run_stage(
    db: str,
    stage: str,
    request: Request,
    report: Any,
    *,
    ticket: str,
    rerun: bool,
    shown: str | None = None,
    backends: Sequence[str] | None = None,
    admit: bool = True,
) -> StageResult:
    """Run the backends of `stage` in order; the first result that is not `pass` ends it.

    `report` gets one `GateRun` per backend run. `rerun` allows the rerun of a non-shell
    backend whose options set `rerun = true` (ADR-0079 Decision 6). No backend exception
    escapes: it gives `env` (Decision 9). `backends` replaces the stage's configured list and
    `admit=False` runs without an admission slot (both for `orch gate run`).
    """
    from ..platform import config

    shown = request.selector if shown is None else shown
    extras: list[str] = []
    flaky: tuple[str, str, tuple[str, ...]] | None = None
    last = ""
    for name in config.C.stage_backends(db, stage) if backends is None else backends:
        last = name
        cls = hooks.GATE_BACKENDS.get(name)
        if cls is None:
            log(f"gate: backend {name} not registered")
            _report_refused(report, shown, name)
            return StageResult(_env_result(), name, flaky, "|".join(extras))
        options = config.C.backend_options(db, name)
        asked = replace(request, stage=stage, options=options)
        try:
            backend = cls(options)
            wants = name != "shell" and options.get("rerun") is True and rerun
        except Exception as e:  # noqa: BLE001 - a plugin must not stop the loop
            log(f"gate: backend {name} raised {type(e).__name__}")
            _report_refused(report, shown, name)
            return StageResult(_env_result(), name, flaky, "|".join(extras))
        result = _run_once(
            db,
            name,
            backend,
            asked,
            report,
            ticket=ticket,
            rerun=False,
            more=wants,
            shown=shown,
            admit=admit,
        )
        if wants and result.status == "fail" and not result_collection_failure(result):
            env = {k: v for k, v in asked.env.items() if k != "ORCH_GATE_REPORT"}
            again = replace(asked, rerun_tests=result.failed_tests, report_dir="", env=env)
            second = _run_once(
                db,
                name,
                backend,
                again,
                report,
                ticket=ticket,
                rerun=True,
                more=False,
                shown=shown,
                admit=admit,
            )
            if second.status == "pass":
                flaky = flaky or (name, result.output[-2000:], result.failed_tests)
            result = second
        if result.status != "pass":
            return StageResult(result, name, flaky, "|".join(extras))
        if result.extra_fingerprint:
            extras.append(result.extra_fingerprint)
    return StageResult(Result("pass"), last, flaky, "|".join(extras))


def _report_refused(report: Any, shown: str, name: str) -> None:
    """The `report` call of a backend that never ran (not registered, constructor raised)."""
    from ..platform import journal
    from . import gate as gate_adapter

    at = journal.now()
    try:
        report(
            gate_adapter.GateRun(False, shown, at, at, 0.0, "env", False, backend=name, steps=[])
        )
    except Exception as e:  # noqa: BLE001 - a report must not change the gate result
        log(f"gate: report failed: {type(e).__name__}")
