"""Logging and subprocess helpers."""

from __future__ import annotations

import os
import shutil
import subprocess
import time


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


def sh(cmd, cwd, check=True, timeout=None, extra_env=None):
    cmd = resolve(cmd)
    env = os.environ.copy()
    env.update(extra_env or {})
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
    )


def git(*args, cwd, check=True):
    return sh(["git", *args], cwd=cwd, check=check)
