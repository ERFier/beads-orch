"""Logging and subprocess helpers."""

from __future__ import annotations

import os
import subprocess
import time


def log(msg: str) -> None:
    print(f"[orch {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def sh(cmd, cwd, check=True, timeout=None, extra_env=None):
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
