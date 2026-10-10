"""Logging and subprocess helpers."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import sysconfig
import threading
import time
from pathlib import Path

SCRUBBED_VARS = ("ORCH_CONFIG", "VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH")


def log(msg: str) -> None:
    print(f"[orch {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def resolve(cmd: list[str]) -> list[str]:
    """Replace a bare program name with its full PATH-resolved path.

    If cmd[0] already contains a path separator it is returned unchanged.
    Raises FileNotFoundError when the name is not found on PATH.
    """
    name = cmd[0]
    if os.sep in name or (os.altsep and os.altsep in name):
        return cmd
    p = shutil.which(name)
    if p is None:
        raise FileNotFoundError(f"{name} not found on PATH")
    return [p, *cmd[1:]]


def _kill_tree(p: subprocess.Popen) -> None:
    """Kill p's process group/tree: SIGTERM then SIGKILL after 5 s on POSIX, taskkill on Windows."""
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(p.pid)],
            capture_output=True,
        )
    else:
        import signal

        try:
            pgid = os.getpgid(p.pid)
        except ProcessLookupError:
            return
        try:
            os.killpg(pgid, signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(pgid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def _drain(stream, buf: list) -> None:
    """Read *stream* into *buf* in 4096-char chunks until EOF or pipe error."""
    try:
        while True:
            chunk = stream.read(4096)
            if not chunk:
                break
            buf.append(chunk)
    except OSError:
        pass


def own_group() -> dict:
    """Popen kwargs that start a child in its own process group (Windows) or session (POSIX).

    The console interrupt (Ctrl+C, Ctrl+Break) then reaches only orch, whose handler decides
    how to stop; a bd or git call that happens to run at that moment is not killed with it.
    """
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def _norm(path: str) -> str:
    return os.path.normcase(os.path.realpath(path))


def scrub_env(env: dict[str, str], bin_dir: Path) -> dict[str, str]:
    """Return a copy of env without orch's Python environment (ADR-0007 Decision 3).

    Removes SCRUBBED_VARS, drops PATH entries that resolve to the running interpreter's scripts
    directory or to the virtualenv's bin/Scripts directory, and prepends bin_dir.
    """
    out = {k: v for k, v in env.items() if k not in SCRUBBED_VARS}
    drop = {_norm(sysconfig.get_path("scripts"))}
    venv = env.get("VIRTUAL_ENV")
    if venv:
        drop.add(_norm(os.path.join(venv, "Scripts" if sys.platform == "win32" else "bin")))
    entries = env.get("PATH", "").split(os.pathsep) if env.get("PATH") else []
    kept = [e for e in entries if not e or _norm(e) not in drop]
    out["PATH"] = os.pathsep.join([str(bin_dir), *kept])
    return out


def sh(cmd, cwd, check=True, timeout=None, extra_env=None, group=False, scrub=None):
    """Run cmd and capture its output.

    scrub: Path of <data_dir>/bin for agent runs (ADR-0007 Decision 3); only agents.run_agent
    passes it.
    """
    cmd = resolve(cmd)
    env = os.environ.copy()
    if scrub is not None:
        env = scrub_env(env, scrub)
    env.update(extra_env or {})
    if not group:
        return subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=check,
            timeout=timeout,
            **own_group(),
        )
    popen_kwargs = {
        "cwd": cwd,
        "env": env,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "encoding": "utf-8",
        "errors": "replace",
        **own_group(),
    }
    p = subprocess.Popen(cmd, **popen_kwargs)

    out_buf: list[str] = []
    err_buf: list[str] = []
    out_t = threading.Thread(target=_drain, args=(p.stdout, out_buf), daemon=True)
    err_t = threading.Thread(target=_drain, args=(p.stderr, err_buf), daemon=True)
    out_t.start()
    err_t.start()

    deadline = None if timeout is None else time.monotonic() + timeout
    try:
        while True:
            if deadline is None:
                slice_t = 0.1
            else:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(cmd, timeout)
                slice_t = min(0.1, remaining)
            try:
                p.wait(timeout=slice_t)
                break
            except subprocess.TimeoutExpired:
                if deadline is not None and time.monotonic() >= deadline:
                    raise subprocess.TimeoutExpired(cmd, timeout) from None
    except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
        _kill_tree(p)
        out_t.join(timeout=5)
        err_t.join(timeout=5)
        stdout = "".join(out_buf)
        stderr = "".join(err_buf)
        if isinstance(exc, subprocess.TimeoutExpired):
            exc.stdout = stdout
            exc.stderr = stderr
        raise

    out_t.join(timeout=5)
    err_t.join(timeout=5)
    if out_t.is_alive() or err_t.is_alive():
        _kill_tree(p)
        stdout = "".join(out_buf)
        stderr = "".join(err_buf)
        exc = subprocess.TimeoutExpired(cmd, timeout)
        exc.stdout = stdout
        exc.stderr = stderr
        raise exc

    stdout = "".join(out_buf)
    stderr = "".join(err_buf)
    result = subprocess.CompletedProcess(cmd, p.returncode, stdout, stderr)
    if check and p.returncode:
        raise subprocess.CalledProcessError(p.returncode, cmd, stdout, stderr)
    return result


def git(*args, cwd, check=True):
    return sh(["git", *args], cwd=cwd, check=check)
