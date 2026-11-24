"""The `orch_agent_on_path` fixture: a real orch-agent wrapper on PATH for direct run-path tests."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.component("runner")


@pytest.fixture
def ambient_orch_agent(tmp_path, monkeypatch):
    """Put a failing orch-agent stub on PATH, as a developer machine may hold one."""
    stub_dir = tmp_path / "ambient-bin"
    stub_dir.mkdir()
    stub = stub_dir / "orch-agent"
    stub.write_text("#!/bin/sh\nexit 1\n")
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    monkeypatch.setenv("PATH", f"{stub_dir}{os.pathsep}{os.environ['PATH']}")
    return stub_dir


def test_wrapper_is_first_on_path(ambient_orch_agent, orch_agent_on_path):
    found = shutil.which("orch-agent")
    assert found is not None
    assert Path(found).resolve().parent == orch_agent_on_path.resolve()
    assert Path(found).resolve().parent != ambient_orch_agent.resolve()


def test_fake_agent_result_reaches_the_result_file(tmp_path, orch_agent_on_path):
    result_file = tmp_path / ".orch-result.json"
    obj = {"status": "done", "summary": "fixture check"}
    env = {
        **os.environ,
        "ORCH_RESULT_FILE": str(result_file),
        "ORCH_AGENT_CONFIG": str(tmp_path / "agent.json"),
    }
    wrapper = orch_agent_on_path / "orch-agent"
    proc = subprocess.run(
        [str(wrapper), "result"],
        input=json.dumps(obj),
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(result_file.read_text(encoding="utf-8")) == obj


def test_workspace_keeps_the_wrapper(workspace, orch_agent_on_path):
    workspace()
    found = shutil.which("orch-agent")
    assert found is not None
    assert Path(found).resolve().parent == orch_agent_on_path.resolve()
