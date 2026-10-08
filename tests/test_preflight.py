"""Preflight checks: program resolution and shell working-directory fidelity."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

_SRC = str(Path(__file__).parent.parent / "src")


def _orch(ws, *args, extra_env=None):
    env = dict(os.environ)
    env["PYTHONPATH"] = _SRC + os.pathsep + env.get("PYTHONPATH", "")
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", *args],
        cwd=ws.root / "sys",
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )


def test_missing_tool_program_exits_2(workspace):
    """orch run exits 2 before dispatching when a role's tool program is missing."""
    extra = """
[tools.missing-tool]
cmd = ["orch-no-such-program-xyz-abc"]
coauthor = "Test <test@example.invalid>"

[roles.missing-role]
level = "repo"
kind = "work"
tool = "missing-tool"
prompt = "worker.md"
"""
    ws = workspace(extra_roles=extra)
    r = _orch(ws, "run", "--once")
    assert r.returncode == 2
    combined = r.stdout + r.stderr
    assert "orch-no-such-program-xyz-abc" in combined
    assert "missing-role" in combined


def _make_fake_bash(bin_dir: Path) -> None:
    """Install a fake `bash` that always exits 1 (simulates a shell that ignores cwd).

    Creates a platform-appropriate script: .cmd on Windows, executable shell script on POSIX.
    """
    if sys.platform == "win32":
        fake = bin_dir / "bash.cmd"
        fake.write_text("@echo off\nexit /b 1\n")
    else:
        fake = bin_dir / "bash"
        fake.write_text("#!/bin/sh\nexit 1\n")
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)


def test_shell_ignores_cwd_exits_2(workspace, tmp_path):
    """orch run exits 2 when the bash on PATH ignores the working directory."""
    ws = workspace()

    fake_bin = tmp_path / "fake-bash-bin"
    fake_bin.mkdir()
    _make_fake_bash(fake_bin)

    patched_path = str(fake_bin) + os.pathsep + os.environ.get("PATH", "")
    r = _orch(ws, "run", "--once", extra_env={"PATH": patched_path})
    assert r.returncode == 2
    combined = r.stdout + r.stderr
    assert "bash" in combined.lower()


def test_normal_workspace_logs_bash_once(workspace):
    """Normal workspace run completes and logs the resolved bash path exactly once."""
    ws = workspace()
    r = _orch(ws, "run", "--once")
    assert r.returncode == 0
    combined = r.stdout + r.stderr
    bash_log_lines = [
        line for line in combined.splitlines() if "preflight" in line and "bash" in line
    ]
    assert len(bash_log_lines) == 1
