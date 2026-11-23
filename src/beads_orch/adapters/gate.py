"""The gate's stage run and its files: script, data files, stages, reruns, probes (REQ-692).

The only module that writes the gate script and the gate data files, starts a gate stage, rerun,
probe or single gate command, and reads the hang, profile and resource readings of a stage
(ADR-0163 Decision 3). This module does not import `gitops` at module level.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

from ..core import text
from ..core.admission import rule_work
from ..core.failures import classify_gate
from ..platform import confkeys, journal
from ..platform.config import C
from ..platform.util import log, make_run_temp, remove_run_temp, run_temp, sh
from .gatebackends import Request, ShellBackend, StageResult, finding, run_local, run_stage


def head(path: str | Path, rev: str = "HEAD") -> str:
    """`git rev-parse <rev>` in path; "" on any failure (`gitops._head`, read at call time)."""
    from .git import ops

    return ops._head(path, rev)


def safe(fn: Callable[[], Any]) -> Any:
    """`fn()`, or None when it raises: a host reading never fails a gate (ADR-0064)."""
    try:
        return fn()
    except Exception:  # noqa: BLE001
        return None


def gate_script(setup: str, command: str, check: str = "") -> str:
    """The script for the gate shell (ADR-0011 Decision 1, ADR-0040 Decision 2).

    `command` alone when setup and check are empty; the setup and check blocks each report
    their failure through ORCH_GATE_STATUS.
    """
    head = ""
    for name, body in (("setup", setup), ("check", check)):
        if not body:
            continue
        mark = '[ -z "${ORCH_GATE_PHASES:-}" ] || printf '
        begin = f"{mark}'begin {name}\\n' >> \"$ORCH_GATE_PHASES\"\n"
        end = f'{mark}\'end {name} %s\\n\' "$s" >> "$ORCH_GATE_PHASES"'
        ok = f"}} && s=0 || s=$?\n{end}\n"
        fail = f'[ "$s" = 0 ] || {{ printf {name} > "$ORCH_GATE_STATUS"; exit "$s"; }}\n'
        head += f"{begin}{{ {body}\n{ok}{fail}"
    return head + command


def remove_status(status: str) -> None:
    """Remove the gate status file; a failed removal is logged, never raised."""
    try:
        Path(status).unlink(missing_ok=True)
    except OSError as e:
        log(f"gate status file not removed: {e}")


def status_word(status: str) -> str:
    """The stripped content of the status file; any problem means ""."""
    try:
        fd = os.open(status, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return ""
            return os.read(fd, 64).decode("utf-8", errors="replace").strip()
        finally:
            os.close(fd)
    except OSError:
        return ""


def setup_failed(status: str) -> bool:
    """True when the status file holds exactly `setup`; any problem means False."""
    return status_word(status) == "setup"


def as_text(value: object) -> str:
    """Output attached to a TimeoutExpired: str, bytes or None."""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value if isinstance(value, str) else ""


class GateFiles(NamedTuple):
    """The data files of one gate (ADR-0028 Decisions 2 and 4)."""

    env: dict[str, str]  # ORCH_GATE_SCOPE, and ORCH_GATE_CHANGED / ORCH_GATE_REPORT when made
    changed: str  # path of the changed-paths file, "" when none
    report: str  # path of the report directory, "" when none
    run_dir: str = ""  # the per-run directory holding both (ADR-0042), "" when none


def run_root() -> Path:
    """Where per-run temp dirs go: `[workspace] temp_root`, or the system temp dir unloaded."""
    root = getattr(C, "tmp_root", None)
    return root if isinstance(root, Path) else Path(tempfile.gettempdir())


def changed_paths(
    path: str, changed_base: str | None, *, direct: bool = False
) -> tuple[str, ...] | None:
    """The paths changed against `changed_base` by git's own diff; None when git cannot tell.

    `direct` diffs the two trees (`<base> HEAD`) instead of from the merge base (`<base>...HEAD`).
    """
    if changed_base is None:
        return None
    try:
        r = sh(
            [
                "git",
                "diff",
                "--name-only",
                "-z",
                "--no-renames",
                "--no-ext-diff",
                "--end-of-options",
            ]
            + ([changed_base, "HEAD"] if direct else [f"{changed_base}...HEAD"])
            + ["--"],
            cwd=path,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode:
        return None
    return tuple(p for p in r.stdout.split("\0") if p)


def _changed_paths(path: str, changed_base: str | None, *, direct: bool = False) -> bytes:
    """NUL-separated changed paths against `changed_base`; `*\0` when git cannot tell."""
    return _changed_bytes(changed_paths(path, changed_base, direct=direct))


def _changed_bytes(paths: tuple[str, ...] | None) -> bytes:
    if paths is None:
        return b"*\0"
    return "".join(p + "\0" for p in paths).encode("utf-8", errors="replace")


_NOT_COMPUTED: tuple[str, ...] = ("<not computed>",)  # default of `paths`, compared by identity
# Private copies of the pure readers of `services.gate` (ADR-0119: an adapter does not import
# services); tests/unit/test_gate_boundary.py pins them equal.
_ID_OK = re.compile(r"[A-Za-z0-9_./:\[\]-]{1,200}")
_ID_LINE = re.compile(r"^(FAILED|ERROR) (\S+)", re.MULTILINE)
_COLLECTION_FAILURE = re.compile(
    r"Different tests were collected between|collection failure"
    r"|errors? during collection|ERROR collecting|worker 'gw\d+' crashed"
    r"|node down: Not properly terminated",
    re.IGNORECASE,
)


def _gate_test_ids(out: str) -> list[str]:
    """Test ids from pytest summary lines; display only, never an argument (REQ-6)."""
    ids: list[str] = []
    for m in _ID_LINE.finditer(out):
        tid = m.group(2)
        if tid.startswith("-") or not _ID_OK.fullmatch(tid) or tid in ids:
            continue
        ids.append(tid)
        if len(ids) == 10:
            break
    return ids


def _collection_failure(out: str) -> str:
    """The marker of a gate failure that is no test failure, else "" (ny9l)."""
    m = _COLLECTION_FAILURE.search(out)
    return m.group(0) if m else ""


def gate_files(
    path: str,
    scope: str,
    *,
    changed: bool,
    changed_base: str | None,
    report: bool,
    paths: tuple[str, ...] | None = _NOT_COMPUTED,
    direct: bool = False,
) -> GateFiles:
    """Create the gate's data files (ADR-0028 Decisions 2 and 4); a git failure writes `*`.

    Both go into one per-run directory under `run_root()` (ADR-0042), removed with them.
    `paths` is the diff run_gate already computed; left out, it is computed here, `direct` as
    a two-tree diff against `changed_base` (attempt gates) instead of from the merge base.
    """
    env = {"ORCH_GATE_SCOPE": scope}
    changed_path = report_path = ""
    data = b""
    if changed:
        if changed_base == "":
            data = b""
        elif paths is _NOT_COMPUTED:
            data = _changed_paths(path, changed_base, direct=direct)
        else:
            data = _changed_bytes(paths)
    run_dir = make_run_temp(run_root(), "files") if changed or report else None
    where = None if run_dir is None else str(run_dir)
    try:
        if changed:
            fd, changed_path = tempfile.mkstemp(prefix="orch-gate-changed-", dir=where)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            env["ORCH_GATE_CHANGED"] = changed_path
        if report:
            report_path = tempfile.mkdtemp(prefix="orch-gate-report-", dir=where)
            env["ORCH_GATE_REPORT"] = report_path
    except OSError:
        remove_gate_files(GateFiles(env, changed_path, report_path, where or ""))
        raise
    return GateFiles(env, changed_path, report_path, where or "")


def remove_gate_files(f: GateFiles) -> None:
    """Remove both and their per-run directory; a failed removal is logged, never raised."""
    try:
        _remove_gate_files(f)
    finally:
        if f.run_dir:
            remove_run_temp(Path(f.run_dir))


def _remove_gate_files(f: GateFiles) -> None:
    if f.changed:
        try:
            Path(f.changed).unlink(missing_ok=True)
        except OSError as e:
            log(f"gate changed-paths file not removed: {e}")
    if f.report:
        try:
            shutil.rmtree(f.report)
        except OSError as e:
            log(f"gate report directory not removed: {e}")


gate_readings = threading.local()  # (peak_rss_mb, cpu_s, phases) of this thread's last stage_run


gate_profile = threading.local()  # (gate_workers, nice, cpus) of this thread's last stage_run


gate_admission = (
    threading.local()
)  # (work, mem_mb, cores, source) the admission of the last gate used


gate_started = threading.local()  # (start, monotonic) after admission of this thread's last gate


gate_hang = threading.local()  # (idle_max_s, (idle_s, after_s) | None) of the last local gate


def take_hang() -> tuple[int | None, tuple[int, int] | None]:
    """The hang readings of the last local gate of this thread, cleared by the read."""
    got = getattr(gate_hang, "value", None) or (None, None)
    gate_hang.value = None
    return got


def take_started(default: tuple[datetime, float]) -> tuple[datetime, float]:
    """When the last `stage_run` of this thread's process started (after admission), once."""
    got = getattr(gate_started, "value", None) or default
    gate_started.value = None
    return got


def take_admission() -> tuple[str, float | None, float | None, str] | None:
    """The admission key and estimate of the last gate of this thread, cleared by the read."""
    got = getattr(gate_admission, "value", None)
    gate_admission.value = None
    return got


def take_readings() -> tuple[float | None, float | None, list[dict] | None]:
    """The readings of the last `stage_run` of this thread, cleared by the read."""
    got = getattr(gate_readings, "value", None) or (None, None, None)
    gate_readings.value = None
    return got


def take_profile() -> tuple[int | None, int, int | None]:
    """The (gate_workers, nice, cpus) of the last `stage_run` of this thread, cleared by the
    read."""
    got = getattr(gate_profile, "value", None) or (None, 0, None)
    gate_profile.value = None
    return got


def stage_run(
    db: str,
    path: str,
    setup: str,
    command: str,
    timeout: int,
    *,
    env: Mapping[str, str] | None = None,
    check: str = "",
    profile: bool = True,
    stage: str = "",
    ticket: str = "",
    light: bool = False,
) -> tuple[int | None, str, bool, bool]:
    """(returncode or None on timeout, stdout+stderr, setup_failed, check_failed).

    With a `stage` (attempt, rerun, merge, release, pipeline) the process start waits for
    `pool.admit` as a gate (ADR-0046 D3); without one, as for `probe_gate`, it starts at once.

    `profile`: the active schedule profile adds ORCH_GATE_WORKERS to the environment and lowers
    the priority of the process group (ADR-0045 D6, D7); only the environment, so the
    fingerprint and the recorded command stay as they are.

    The run gets its own temp dir under `run_root()` as TMPDIR, TEMP and TMP, only through the
    environment, so neither the command text nor the reuse fingerprint changes (ADR-0042). It
    holds the status file and is removed afterwards, also after a timeout or an interrupt.
    """
    request = Request(
        repo=db,
        worktree=path,
        tree="",
        commit="",
        stage=stage,
        selector=command,
        check=check,
        setup=setup,
        changed=None,
        report_dir="",
        env=dict(env or {}),
        timeout_s=timeout,
        resources={},
        run_dir="",
        options={},
        light=light,
    )
    run = run_local(ShellBackend({}), request, db=db, stage=stage, ticket=ticket, profile=profile)
    return run.rc, run.output, run.setup_failed, run.check_failed


@dataclass(frozen=True)
class CommandRun:
    rc: int | None
    output: str
    setup_failed: bool
    duration_s: float


def run_command(db: str, path: Path, command: str, timeout: int, ticket: str = "") -> CommandRun:
    """Run an operator command with the repository's gate setup and shell (ADR-0026 D5)."""
    started = time.monotonic()
    gate_started.value = None
    rc, output, setup_failed, _check_failed = stage_run(
        db,
        str(path),
        C.repos[db].get("gate_setup", ""),
        command,
        timeout,
        stage="pipeline",
        ticket=ticket,
    )
    _t0, started = take_started((journal.now(), started))
    return CommandRun(rc, output, setup_failed, time.monotonic() - started)


def probe_gate(
    db: str, cwd: str, command: str, timeout: int, output: list[str] | None = None
) -> tuple[int | None, bool]:
    """Run `command` like a gate of repo `db` in `cwd` (ADR-0023 D5).

    The output is dropped unless the caller passes a list `output`: the output is then appended
    to it, so doctor can show the tail of a failed `gate_setup`."""
    setup = C.repos[db].get("gate_setup", "")
    rc, out, setup_failed, _check_failed = stage_run(
        db, cwd, setup, command, timeout, profile=False
    )
    if output is not None:
        output.append(out)
    return rc, setup_failed


def stage_backends(db: str, stage: str) -> list[str]:
    """The backend names of a gate stage; `["shell"]` when the config has no such setting."""
    getter = getattr(C, "stage_backends", None)
    return getter(db, stage) if getter else ["shell"]


_WORKER_ID = re.compile(r"(?:^|::)gw\d+$")
_REPORT_READ_LIMIT = 8 * 1024 * 1024


def report_collection_failure(directory: str) -> str:
    """ "collection failure" when the JUnit report in `directory` has failures and every one is
    a worker id (`::gw3`) or says `collection failure`, else "". Never raises (ny9l)."""
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return ""
    return files_collection_failure([os.path.join(directory, n) for n in names])


def files_collection_failure(paths: Sequence[str]) -> str:
    """The same rule over the given JUnit files (non-`.xml`, links, oversize ones skipped)."""
    try:
        failing = 0
        for path in paths:
            if (
                not path.endswith(".xml")
                or os.path.islink(path)
                or not os.path.isfile(path)
                or os.path.getsize(path) > _REPORT_READ_LIMIT
            ):
                continue
            with open(path, "rb") as f:
                root = ET.fromstring(f.read())  # noqa: S314 (own report, size capped)
            for case in root.iter("testcase"):
                bad = [c for c in case if c.tag in ("failure", "error")]
                if not bad:
                    continue
                failing += 1
                label = f"{case.get('classname') or ''}::{case.get('name') or ''}"
                said = any("collection failure" in (c.get("message") or "") for c in bad)
                if not said and not _WORKER_ID.search(label):
                    return ""
        return "collection failure" if failing else ""
    except Exception:  # noqa: BLE001 - a report must not change the gate result
        return ""


def failed_finding(cmd: str, out: str, tail: str, why: str = "") -> str:
    """Gate failure finding: failing test ids (display only), the reproduce command, the tail."""
    ids = _gate_test_ids(out)
    named = f" Failing tests: {', '.join(ids)}." if ids else ""
    why = why or _collection_failure(out)
    cause = f" Collection problem, not a test failure ({why}); no rerun." if why else ""
    return f"Acceptance gate failed ({cmd}).{cause}{named} Reproduce with: {cmd}.\n{tail}"


class GateRun(NamedTuple):
    """One gate command run, handed to the `report` callback of `execute` (ADR-0022)."""

    rerun: bool  # False: the gate command; True: gate_rerun
    command: str
    start: datetime  # aware UTC, wall clock
    end: datetime
    seconds: float  # time.monotonic() difference
    outcome: str  # "passed" | "failed" | "timeout" | "env"
    more: bool  # a rerun follows this run
    peak_rss_mb: float | None = None  # measured by orch (REQ-273), never from agent output
    cpu_s: float | None = None
    gate_workers: int | None = None  # the profile of this run (ADR-0049), as asked for
    nice: int = 0
    cpus: int | None = None  # the CPUs orch could use when the gate started (ADR-0064)
    backend: str | None = None  # set for every run of a stage that is not ["shell"] (ADR-0079)
    steps: list[dict] | None = None  # the bounded steps of that run
    fallback_of: str | None = None  # the remote backend a `local` fallback stands for
    phases: list[dict] | None = None  # the phases the gate reported (ADR-0108), if any
    hang: dict | None = None  # {"idle_s", "after_s"} of a hung gate (REQ-540); outcome "timeout"
    idle_max_s: int | None = None  # longest stretch below the CPU threshold (local gates)
    flaky_tests: tuple[str, ...] = ()  # the first run's test ids; set only on a rerun (REQ-561)
    # work, MB, cores, estimate source admitted at
    admission: tuple[str, float | None, float | None, str] | None = None


gate_hung_seen = threading.local()  # (idle_s, after_s) | None of the last backend run


def hang_dict(hung: tuple[int, int] | None) -> dict | None:
    return None if hung is None else {"idle_s": hung[0], "after_s": hung[1]}


def hang_why(cmd: str, hung: tuple[int, int], db: str, stage: str, ticket: str, out: str) -> str:
    """Log the hang and return the finding of a hung gate (REQ-540)."""
    from ..platform import progress  # lazy: progress imports the journal readers

    expect = progress.estimate("gate", db, {"stage": stage, "outcome": "passed"})
    usually = "no estimate" if expect is None else f"usually {text.duration_text(expect)}"
    if hung[0] == 0:  # a real hang has idle_s >= gate_hang_idle_s (>= 60): 0 is the rerun bound
        what = f"rerun still running after {hung[1]} s, past its bound ({usually})"
    else:
        what = f"no CPU for {hung[0]} s after {hung[1]} s ({usually})"
    log(f"{ticket or db}: {stage} gate hung: {what}")
    return f"Acceptance gate hung ({cmd}): {what}; last output:\n{out[-2500:]}"


def gate_request(
    db: str,
    path: str | Path,
    stage: str,
    selector: str,
    *,
    check: str = "",
    changed: tuple[str, ...] | None = None,
    tree: str = "",
    files: GateFiles | None = None,
    resources: bool = True,
    rules: tuple[str, ...] = (),
    light: bool = False,
) -> Request:
    """The `Request` of one gate stage for the backends (ADR-0079); shared by every gate path."""
    act = None
    if resources:
        from ..platform import schedule  # lazy: agentcli must not import it (REQ-255)

        act = schedule.current()
        cpus = safe(schedule.usable_cpus)
    return Request(
        repo=db,
        worktree=str(path),
        tree=tree,
        commit=head(path),
        stage=stage,
        selector=selector,
        check=check,
        setup=C.repos[db].get("gate_setup", ""),
        changed=changed,
        report_dir=files.report if files is not None else "",
        env=dict(files.env) if files is not None else {},
        timeout_s=C.general.get("timeout_s", confkeys.default("general.timeout_s")),
        resources=(
            {
                "gate_workers": act.gate_workers,
                "nice": act.nice or 0,
                "cpus": cpus,
            }
            if act is not None
            else {}
        ),
        run_dir="",
        options={},
        rules=rules,
        light=light,
    )


def execute(
    db: str,
    cmd: str,
    path: str | Path,
    report: Callable[[GateRun], None] | None = None,
    *,
    files: GateFiles | None = None,
    check: str = "",
    command: str | None = None,
    stage: str = "attempt",
    ticket: str = "",
    rerun: bool = True,
    backend_stage: str = "",
    changed: tuple[str, ...] | None = None,
    tree: str = "",
    info: dict[str, str] | None = None,
    rules: tuple[str, ...] | None = None,
    light: bool = False,
) -> tuple[bool, str, str, tuple[str, list[str]] | None]:
    """Run `cmd` through the gate shell, rerun once with `gate_rerun` (ADR-0013 Decision 3).

    Returns (ok, why, gate_kind, flaky); flaky is (first run's output tail, its test ids) when
    only the rerun passed, else None. `rerun=False` runs no `gate_rerun`. `report` is called
    after each run and never changes the return value (a failing `report` is logged and
    ignored). With `check`, the first run executes `command` (default `cmd`) after the check;
    `cmd` is the composed text for reports.

    A stage whose backends are not exactly `["shell"]` runs through `run_stage` instead
    (ADR-0079); `info` then gets `backend` (who ended the stage or passed flaky) and `extra`.
    `info["output"]` is the last 2500 characters of the output of the last run, on every path.
    """
    setup = C.repos[db].get("gate_setup", "")
    timeout = C.general.get("timeout_s", confkeys.default("general.timeout_s"))
    bstage = backend_stage or ("attempt" if stage == "attempt" else "base")
    if stage_backends(db, bstage) != ["shell"]:
        request = gate_request(
            db,
            path,
            bstage,
            cmd if command is None else command,
            check=check,
            changed=changed,
            tree=tree,
            files=files,
            rules=tuple(rules or ()),
            light=light,
        )
        done = run_stage(db, bstage, request, report, ticket=ticket, rerun=rerun, shown=cmd)
        if info is not None:
            info["backend"] = done.backend
            info["extra"] = done.extra
        ok, why, kind = stage_verdict(done, cmd, request.selector, timeout, ticket, bstage, db)
        if info is not None:
            info["output"] = done.result.output[-2500:]
        flaky = None
        if ok and done.flaky is not None:
            if info is not None:
                info["backend"] = done.flaky[0]
            flaky = (done.flaky[1], list(done.flaky[2]))
        return ok, why, kind, flaky

    def once(
        command: str,
        rerun: bool,
        more: bool,
        check: str = "",
        shown: str | None = None,
        first_ids: Sequence[str] = (),
    ) -> tuple[int | None, str, bool, str, bool]:
        t0, m0 = journal.now(), time.monotonic()
        env = None
        if files is not None:
            env = dict(files.env)
            if rerun:
                env.pop("ORCH_GATE_REPORT", None)
        rc, out, setup_failed, check_failed = stage_run(
            db,
            str(path),
            setup,
            command,
            timeout,
            env=env,
            check=check,
            stage="rerun" if rerun else rule_work(stage, rules, cmd),
            ticket=ticket,
            light=light,
        )
        if info is not None:
            info["output"] = out[-2500:]
        t0, m0 = take_started((t0, m0))  # the wait for admission is not run time
        end, seconds = journal.now(), time.monotonic() - m0
        peak_rss_mb, cpu_s, phases = take_readings()
        gate_workers, nice, cpus = take_profile()
        admitted = take_admission()
        idle_max_s, hung = take_hang()
        hangs.append(hung)
        kind = "code"
        if rc is None:
            outcome = "timeout"
        elif rc == 0:
            outcome = "passed"
        else:
            kind = classify_gate(rc, out, shell=C.gate_shell[0], setup_failed=setup_failed)
            outcome = "env" if setup_failed or kind == "env" else "failed"
        if report is not None:
            try:
                report(
                    GateRun(
                        rerun,
                        command if shown is None else shown,
                        t0,
                        end,
                        seconds,
                        outcome,
                        more and outcome == "failed" and not check_failed,
                        peak_rss_mb,
                        cpu_s,
                        gate_workers,
                        nice,
                        cpus,
                        phases=phases,
                        hang=hang_dict(hung) if outcome == "timeout" else None,
                        idle_max_s=idle_max_s,
                        flaky_tests=tuple(first_ids) if rerun else (),
                        admission=admitted,
                    )
                )
            except Exception as e:  # noqa: BLE001 - a report must not change the gate result
                log(f"gate: report failed: {type(e).__name__}")
        return rc, out, setup_failed, kind, check_failed

    hangs: list[tuple[int, int] | None] = []

    rerun_cmd = C.repos[db].get("gate_rerun", "")
    has_rerun = rerun and isinstance(rerun_cmd, str) and bool(rerun_cmd)
    rc, out, setup_failed, gate_kind, check_failed = once(
        cmd if command is None else command, False, has_rerun, check, cmd
    )
    if rc is None:
        if hangs and hangs[-1] is not None:
            return False, hang_why(cmd, hangs[-1], db, stage, ticket, out), "code", None
        why = f"Acceptance gate timed out ({cmd}) after {timeout} s; last output:\n{out[-2500:]}"
        return False, why, "code", None
    if rc == 0:
        return True, "", "code", None
    if check_failed and gate_kind == "code":
        why = f"Attempt check failed ({check}). Reproduce with: {check}.\n{out[-2500:]}"
        return False, why, "code", None
    broken = _collection_failure(out)
    if not broken and files is not None and files.report and gate_kind == "code":
        broken = report_collection_failure(files.report)
    if setup_failed or gate_kind != "code" or not has_rerun or broken:
        if setup_failed:
            return False, f"gate setup failed (exit {rc})\n{out[-2500:]}", gate_kind, None
        return False, failed_finding(cmd, out, out[-2500:], broken), gate_kind, None
    first = failed_finding(cmd, out, out[-1200:])
    rc2, out2, setup_failed2, kind2, _ = once(rerun_cmd, True, False, first_ids=_gate_test_ids(out))
    if rc2 is None:
        if hangs[-1] is not None:
            return (
                False,
                f"{first}\n{hang_why(rerun_cmd, hangs[-1], db, 'rerun', ticket, out2)}",
                "code",
                None,
            )
        return False, f"{first}\nRerun timed out ({rerun_cmd})", "code", None
    if rc2 == 0:
        return True, "", "code", (out[-2000:], _gate_test_ids(out))
    if setup_failed2:
        return False, f"gate setup failed (exit {rc2})\n{out2[-2500:]}", kind2, None
    if kind2 != "code":
        return False, failed_finding(rerun_cmd, out2, out2[-2500:]), kind2, None
    return False, f"{first}\nRerun failed ({rerun_cmd}):\n{out2[-1200:]}", "code", None


def stage_verdict(
    done: StageResult,
    cmd: str,
    selector: str,
    timeout: int,
    ticket: str,
    stage: str,
    db: str = "",
) -> tuple[bool, str, str]:
    """(ok, finding, gate_kind) of a backend stage (ADR-0079 Decision 9)."""
    res, name = done.result, done.backend
    out = res.output[-2500:]
    if res.status == "pass":
        return True, "", "code"
    if res.status == "timeout":
        hung = getattr(gate_hung_seen, "value", None)
        gate_hung_seen.value = None
        if hung is not None:
            work = {"attempt": "attempt", "release": "release"}.get(stage, "merge")
            return False, hang_why(cmd, hung, db, work, ticket, out), "code"
        return (
            False,
            f"Acceptance gate timed out ({cmd}) after {timeout} s; last output:\n{out}",
            "code",
        )
    if res.status == "fail":
        if name == "shell":
            return False, failed_finding(cmd, res.output, out), "code"
        return False, finding(name, selector, res, ticket=ticket, stage=stage, tail=out), "code"
    return False, f"gate backend {name} gave {res.status}\n{out}", "env"


def gate_tree(path: str) -> str | None:
    """`git add -A` + `git write-tree` in path on a temporary index; None when either fails.

    The worktree's real index stays unchanged (ADR-0013 Decision 2); the temporary index lives
    in a per-run directory under `run_root()`, outside the worktree (ADR-0042).
    """
    with run_temp(run_root(), "index") as run_dir:
        return _gate_tree(path, None if run_dir is None else str(run_dir))


def _gate_tree(path: str, where: str | None) -> str | None:
    tmp = ""
    try:
        r = sh(["git", "rev-parse", "--git-path", "index"], cwd=path, check=False)
        idx = r.stdout.strip()
        if r.returncode or not idx:
            return None
        fd, tmp = tempfile.mkstemp(prefix="orch-gate-index-", dir=where)
        os.close(fd)
        src = os.path.join(path, idx)
        if os.path.exists(src):
            shutil.copyfile(src, tmp)
        else:
            os.unlink(tmp)  # no index yet: git creates the file itself
        env = {"GIT_INDEX_FILE": tmp}
        if sh(["git", "add", "-A"], cwd=path, check=False, extra_env=env).returncode:
            return None
        r = sh(["git", "write-tree"], cwd=path, check=False, extra_env=env)
        tree = r.stdout.strip()
        return tree if not r.returncode and tree else None
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        if tmp:
            try:
                Path(tmp).unlink(missing_ok=True)
            except OSError as e:
                log(f"gate index copy not removed: {e}")
