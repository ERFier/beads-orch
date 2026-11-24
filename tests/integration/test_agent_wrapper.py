"""The orch-agent wrapper written at `orch run` start (ADR-0009, REQ-15, REQ-16)."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from beads_orch.adapters.agents import agent_wrapper_files
from tests.unit.test_agent_wrapper import SRC, WINDOWS

pytestmark = pytest.mark.component("runner")


def test_run_writes_wrapper(workspace):
    ws = workspace()
    r = _orch_run(ws)
    assert r.returncode == 0, r.stdout + r.stderr
    f = _bin(ws) / "orch-agent"
    assert f.read_bytes() == agent_wrapper_files(sys.executable, SRC, WINDOWS)["orch-agent"].encode(
        "utf-8"
    )
    if not WINDOWS:
        assert f.stat().st_mode & 0o777 == 0o755


def test_wrapper_help_without_pythonpath(workspace):
    ws = workspace()
    assert _orch_run(ws).returncode == 0
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    exe = _bin(ws) / ("orch-agent.cmd" if WINDOWS else "orch-agent")
    r = subprocess.run([str(exe), "--help"], capture_output=True, text=True, env=env, cwd=ws.root)
    assert r.returncode == 0, r.stderr
    first = r.stdout.split("{", 1)[1].split("}", 1)[0]
    assert sorted(first.split(",")) == ["ask", "backlog", "ids", "result"]


def test_stale_wrapper_replaced(workspace):
    ws = workspace()
    _bin(ws).mkdir(parents=True)
    (_bin(ws) / "orch-agent").write_text("stale")
    assert _orch_run(ws).returncode == 0
    assert (_bin(ws) / "orch-agent").read_bytes().startswith(b"#!/bin/sh\nPYTHONPATH=")


@pytest.mark.skipif(WINDOWS, reason="symlinks need privileges on Windows")
def test_symlink_replaced_target_untouched(workspace, tmp_path):
    ws = workspace()
    target = tmp_path / "target"
    target.write_text("keep")
    _bin(ws).mkdir(parents=True)
    (_bin(ws) / "orch-agent").symlink_to(target)
    assert _orch_run(ws).returncode == 0
    assert not (_bin(ws) / "orch-agent").is_symlink()
    assert target.read_text() == "keep"


def test_foreign_entry_stops_run_before_dispatch(workspace):
    ws = workspace()
    tid = _ticket(ws)
    _bin(ws).mkdir(parents=True)
    (_bin(ws) / "git").write_text("#!/bin/sh\n")
    r = _orch_run(ws)
    assert r.returncode == 2
    assert "git" in r.stdout + r.stderr
    assert ws.issues("csaf-toolkit")[tid]["status"] != "in_progress"
    assert ws.issues("csaf-toolkit")[tid]["status"] == "open"


def test_only_wrapper_files_present_starts(workspace):
    ws = workspace()
    assert _orch_run(ws).returncode == 0
    assert _orch_run(ws).returncode == 0


def _orch_run(ws):
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", "run", "--once"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=os.environ | {"PYTHONPATH": SRC},
    )


def _bin(ws):
    return ws.sys / ".orchestra" / "bin"


def _ticket(ws):
    return ws.bd(
        "csaf-toolkit",
        "create",
        "T",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        json.dumps({"test": "true"}),
        "-p",
        "1",
    )["id"]
