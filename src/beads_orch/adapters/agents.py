"""The process side of an agent run: strategy call, classification, journal line, wrappers.

Moved from `agents` in legacy-dissolution P2-8; `run_agent` and the prompts are `app/agents.py`.
"""

from __future__ import annotations

import importlib.metadata
import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

import beads_orch

from ..core import reviewresult
from ..platform import journal, util
from ..platform.config import (
    C,
    tool_model,
    tool_tier,
)
from ..platform.util import (
    direct_url_editable,
    git,
    log,
    program_path,
)
from . import containers, strategies

GIT_CHECK_TIMEOUT_S = 30


def worktree_changed(cwd: str | Path) -> bool:
    """Tell whether the run's own git working directory has uncommitted changes (REQ-73).

    Fails closed: a failing, slow or missing git, or a top level other than `cwd`, is "not
    changed". Only "status output empty or not" is used.
    """
    try:
        top = git("rev-parse", "--show-toplevel", cwd=cwd, check=False, timeout=GIT_CHECK_TIMEOUT_S)
        if top.returncode != 0 or Path(top.stdout.strip()).resolve() != Path(cwd).resolve():
            return False
        st = git("status", "--porcelain", cwd=cwd, check=False, timeout=GIT_CHECK_TIMEOUT_S)
        return st.returncode == 0 and bool(st.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        return False


def _tool_available(tool: str) -> bool:
    """A configured tool whose program resolves, or that has no `cmd` to check."""
    if tool not in C.tools:
        return False
    cmd = C.tools[tool].get("cmd")
    if not cmd:
        return True
    try:
        return program_path(cmd[0]) is not None
    except Exception:  # noqa: BLE001 - any failure of the program test means unavailable
        return False


class InstallChanged(Exception):
    """orch's own installation changed (or could not be checked) during an agent run."""

    def __init__(self, tid: str, detail: str):
        super().__init__(f"installation changed during run of {tid}: {detail}")
        self.tid = tid
        self.detail = detail


_REQ76_KEYS = {"PATH", "BEADS_DIR", "ORCH_CONFIG", "VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH"}


_ignored_env_keys: set[tuple[str, str]] = set()


def _strategy_env(strategy: strategies.Strategy) -> dict[str, str]:
    """The strategy's extra environment without the keys orch owns (REQ-76), logged once each."""
    out = {}
    for key, value in strategy.env().items():
        if key in _REQ76_KEYS or key.startswith("ORCH_"):
            if (strategy.name, key) not in _ignored_env_keys:
                _ignored_env_keys.add((strategy.name, key))
                log(f"strategy {strategy.name}: ignored environment key {key}")
            continue
        out[key] = value
    return out


def _safe_classify(strategy: strategies.Strategy, stdout: str, stderr: str, tid: str) -> Any:
    """The strategy's Failure for a run's output; a failing plugin strategy counts as None."""
    try:
        return strategy.classify(stdout, stderr)
    except Exception as e:  # noqa: BLE001 - a plugin strategy must not stop the loop
        log(f"{tid}: strategy {strategy.name} failed: {type(e).__name__}")
        return None


def _starting(tool: str, strategy: strategies.Strategy, session: str) -> str:
    """The start log line: the tool, its `[family/model]` label (ADR-0016), the session if any."""
    family, model = strategies.family_of(tool), tool_model(tool)
    label = f" [{family or ''}/{model}]" if family and model else ""
    if not label and (family or model):
        label = f" [{family}]" if family else f" [/{model}]"
    tier = tool_tier(tool)
    label += f" tier {tier}" if tier else ""
    return f"starting {tool}{label}" + (f" (session {session})" if strategy.sessions else "")


def _strategy_call(strategy: strategies.Strategy, name: str, tid: str, *args: Any) -> Any:
    """`strategy.<name>(*args)`; a failing plugin strategy counts as None (REQ-113 a)."""
    try:
        return getattr(strategy, name)(*args)
    except Exception as e:  # noqa: BLE001 - a plugin strategy must not stop the loop
        log(f"{tid}: strategy {strategy.name} failed: {type(e).__name__}")
        return None


def _journal_run(
    db: str,
    tid: str,
    tool: str,
    strategy: strategies.Strategy,
    role: str,
    attempt: int,
    session: Any,
    cwd: Any,
    run: Any,
    kind: str,
    rerun: Any,
    prompt_info: Any = None,
    step: Any = None,
    prompt: Any = None,
) -> None:
    """Append the agent line of one run (ADR-0022 Decisions 2 and 3); never raises."""
    if not journal.enabled():
        return
    try:
        cls: str | None
        if run["timed_out"]:
            cls = "timeout"
        else:
            cls = None if run["res"] is not None and kind == "agent" else kind
        transcript = usage = None
        if run["log"] is not None:
            found = _strategy_call(
                strategy, "transcript", tid, session, cwd, run["start"], run["end"]
            )
            if isinstance(found, Path) and found.is_file():
                transcript = found
                usage = journal.clean_usage(
                    _strategy_call(strategy, "usage", tid, transcript, run["start"], run["end"])
                )
        rc = run["returncode"]
        if run["timed_out"] or run["exc"] is not None or run["log"] is None:
            rc = None
        r = C.roles.get(role) if role else None
        try:
            from ..platform import schedule  # lazy: agentcli must not import it (REQ-255)

            host = schedule.host_info().host
        except Exception:  # noqa: BLE001 - a host reading never fails a run
            host = None
        role_kind = r.get("kind") if isinstance(r, dict) else None
        rank = role_kind == "rank"  # step and prompt size only on rank lines (REQ-547)
        journal.append_agent(
            ticket=tid,
            repo=db,
            role=role,
            kind=role_kind,
            tool=tool,
            provider=strategies.provider_of(tool),
            model=tool_model(tool),
            attempt=attempt,
            rerun=rerun,
            session=session,
            start=run["start"],
            end=run["end"],
            duration_s=run["duration_s"],
            exit=rc,
            cls=cls,
            status=journal.status_word(run["res"]),
            log=run["log"],
            transcript=str(transcript) if transcript else None,
            usage=usage,
            peak_rss_mb=run.get("peak_rss_mb"),
            cpu_s=run.get("cpu_s"),
            host=host,
            prompt=prompt_info,
            step=step if rank else None,
            prompt_bytes=len(prompt.encode("utf-8")) if rank and isinstance(prompt, str) else None,
            findings=reviewresult.finding_counts(run["res"]) if role_kind == "review" else None,
        )
    except Exception as e:  # noqa: BLE001 - the journal must not change a run's outcome
        log(f"{tid}: journal failed: {type(e).__name__}")


def _engine_snapshot() -> Any:
    """Engine object ids before a run; None without `[containers]` or when listing failed."""
    if "containers" not in (getattr(C, "raw", None) or {}):
        return None
    try:
        if containers.settings(C) is None:
            return None
    except containers.EngineError as e:
        log(f"engine snapshot before the agent run skipped: {e}")
        return None
    return containers.snapshot(C)


def _engine_sweep(before: Any, tid: str) -> Any:
    """The history line of the engine objects a run left (REQ-426), or None."""
    if before is None:
        return None
    return containers.sweep(C, before, tid)


def _check_install(tid: str, before: tuple, rf: Any) -> None:
    """Raise InstallChanged if the install differs from `before` or cannot be read again."""
    try:
        after = install_fingerprint()
    except Exception as e:
        rf.unlink(missing_ok=True)
        raise InstallChanged(tid, f"fingerprint failed after the run: {type(e).__name__}") from e
    if after != before:
        rf.unlink(missing_ok=True)
        names = sorted(
            {k for k, v in dict(before).items() if dict(after).get(k) != v}
            | (set(dict(after)) ^ set(dict(before)))
        )
        raise InstallChanged(tid, "changed: " + ", ".join(names))


# ---------------------------------------- orch-agent wrapper (ADR-0009, ADR-0010)

WRAPPER_NAMES = ("orch-agent", "orch-agent.cmd")


POSIX_WRAPPER = "#!/bin/sh\nPYTHONPATH='{d}' exec '{py}' -P -m beads_orch.app.cli.agent \"$@\"\n"


CMD_WRAPPER = (
    '@setlocal DisableDelayedExpansion\r\n@set "PYTHONPATH={d}"\r\n'
    '@"{py}" -P -m beads_orch.app.cli.agent %*\r\n'
)


def _check_wrapper_part(part: str, value: str, bad: str) -> None:
    for ch in value:
        if ch in bad:
            raise ValueError(f'cannot write the orch-agent wrapper: the {part} contains "{ch}"')


def agent_wrapper_files(python: str, import_dir: str, windows: bool) -> dict[str, str]:
    """{filename: exact content} of the wrapper files (ADR-0009 Decisions 2 and 3)."""
    py_part = "interpreter path (sys.executable)"
    dir_part = "package directory (beads_orch import path)"
    _check_wrapper_part(py_part, python, "'\"%" if windows else "'")
    _check_wrapper_part(dir_part, import_dir, "'\"%;" if windows else "':")
    files = {"orch-agent": POSIX_WRAPPER.format(py=python, d=import_dir)}
    if windows:
        files["orch-agent.cmd"] = CMD_WRAPPER.format(py=python, d=import_dir)
    return files


def write_agent_wrapper(
    bin_dir: Path, python: str | None = None, import_dir: str | None = None
) -> None:
    """Write the wrapper files into bin_dir via util.atomic_write (REQ-15, REQ-16)."""
    python = sys.executable if python is None else python
    if import_dir is None:
        import_dir = str(Path(beads_orch.__file__).parent.parent)
    files = agent_wrapper_files(python, import_dir, os.name == "nt")
    bin_dir.mkdir(parents=True, exist_ok=True)
    foreign = sorted(e.name for e in bin_dir.iterdir() if e.name not in WRAPPER_NAMES)
    if foreign:
        raise ValueError(
            f"{bin_dir} holds entries other than the orch-agent wrapper: {', '.join(foreign)}"
        )
    for name, content in files.items():
        # the agent must execute the wrapper
        mode = 0o755 if name == "orch-agent" else None  # noqa: S103
        util.atomic_write(bin_dir / name, content, mode=mode)


def _package_files(pkg_dir: Path) -> tuple[tuple[str, int, int], ...]:
    """Sorted `(relative posix path, size, mtime_ns)` of the package's regular files.

    Stat only, never opens a file. `__pycache__` and `*.pyc` are skipped because imports
    write them during a run.
    """
    rows = []
    for dirpath, dirnames, filenames in os.walk(pkg_dir):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        for name in filenames:
            if name.endswith(".pyc"):
                continue
            path = Path(dirpath, name)
            try:
                st = path.stat()
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            rows.append((path.relative_to(pkg_dir).as_posix(), st.st_size, st.st_mtime_ns))
    return tuple(sorted(rows))


def install_fingerprint(dist: Any = None, pkg_dir: Path | None = None) -> tuple:
    """Hashable summary of orch's own install, as `(part name, value)` pairs.

    Parts: `version`, `location` and `direct_url` (the content of `direct_url.json`) of the
    `beads-orch` distribution, plus `files` (`_package_files`) unless the install is editable
    (PEP 610 `dir_info.editable`). Without a distribution (run from `PYTHONPATH`) only `files`.
    Reads stat data and distribution metadata only, never file content.
    """
    pkg_dir = Path(__file__).parent if pkg_dir is None else pkg_dir
    if dist is None:
        try:
            dist = importlib.metadata.distribution("beads-orch")
        except importlib.metadata.PackageNotFoundError:
            dist = None
    if dist is None:
        return (("files", _package_files(pkg_dir)),)
    direct_url = dist.read_text("direct_url.json") or ""
    parts = [
        ("version", dist.version),
        ("location", str(dist.locate_file(""))),
        ("direct_url", direct_url),
    ]
    if not direct_url_editable(direct_url):
        parts.append(("files", _package_files(pkg_dir)))
    return tuple(parts)
