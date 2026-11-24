"""REQ-79: `orch unpause` is refused inside an agent run (ADR-0015, ADR-0007 Decision 4)."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest

pytestmark = pytest.mark.component("dispatch")

MESSAGE = "dispatcher commands are not available inside an agent run"

MARKER_PLUGIN = """
import os
from pathlib import Path
Path(os.environ["PLUGIN_MARKER"]).write_text("imported")
"""


def _run(ws, *args):
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", *args],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _paused_workspace(workspace, tmp_path, monkeypatch):
    ws = workspace(plugin_files=["plugins/marker.py"])
    (ws.sys / "plugins").mkdir()
    (ws.sys / "plugins" / "marker.py").write_text(MARKER_PLUGIN)
    marker = tmp_path / "plugin-marker"
    monkeypatch.setenv("PLUGIN_MARKER", str(marker))
    state = ws.sys / ".orchestra" / "state.json"
    state.parent.mkdir(exist_ok=True)
    until = datetime.now(UTC) + timedelta(hours=1)
    entry = {
        "until": until.isoformat(),
        "cls": "quota",
        "detail": "limit reached",
        "step": 0,
        "notified": True,
    }
    state.write_text(json.dumps({"paused": {"anthropic": entry}}), encoding="utf-8")
    return ws, state, marker


@pytest.mark.parametrize("args", [["unpause"], ["unpause", "anthropic"]])
def test_req79_a_unpause_refused_in_own_workspace(workspace, tmp_path, monkeypatch, args):
    ws, state, marker = _paused_workspace(workspace, tmp_path, monkeypatch)
    monkeypatch.setenv("ORCH_AGENT_CONFIG", str(ws.sys / "orch.toml"))
    before = state.read_bytes()
    r = _run(ws, *args)
    assert r.returncode == 2, (r.stdout, r.stderr)
    assert MESSAGE in r.stderr
    assert r.stdout == ""
    assert state.read_bytes() == before
    assert not marker.exists()


def test_req79_b_status_still_shows_the_pause(workspace, tmp_path, monkeypatch):
    ws, state, marker = _paused_workspace(workspace, tmp_path, monkeypatch)
    monkeypatch.setenv("ORCH_AGENT_CONFIG", str(ws.sys / "orch.toml"))
    before = state.read_bytes()
    r = _run(ws, "status")
    assert r.returncode == 0, r.stderr
    assert "Paused providers:" in r.stdout
    assert "  anthropic  quota  until " in r.stdout
    assert MESSAGE not in r.stderr
    assert state.read_bytes() == before


def test_req79_c_orch_agent_lists_exactly_ask_backlog_result(workspace, tmp_path, monkeypatch):
    ws, _, _ = _paused_workspace(workspace, tmp_path, monkeypatch)
    monkeypatch.setenv("ORCH_AGENT_CONFIG", str(ws.sys / "orch.toml"))
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch.app.cli.agent", "--help"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r.returncode == 0, r.stderr
    line = next(x for x in r.stdout.splitlines() if x.strip().startswith("{"))
    assert set(line.strip().strip("{}").split(",")) == {"ask", "backlog", "ids", "result"}
    assert "unpause" not in r.stdout


def test_req79_d_without_the_variable_unpause_works(workspace, tmp_path, monkeypatch):
    ws, state, marker = _paused_workspace(workspace, tmp_path, monkeypatch)
    current = json.loads(state.read_text(encoding="utf-8"))
    current["paused"]["manual-provider"] = {
        "cls": "manual",
        "by": "operator",
        "since": datetime.now(UTC).isoformat(),
        "until": None,
        "reason": "maintenance",
    }
    current["dispatch_pause"] = {
        "by": "operator",
        "since": datetime.now(UTC).isoformat(),
        "until": None,
        "reason": "maintenance",
    }
    state.write_text(json.dumps(current), encoding="utf-8")
    monkeypatch.delenv("ORCH_AGENT_CONFIG", raising=False)
    r = _run(ws, "unpause", "anthropic")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[-1:] == ["unpaused anthropic (quota)"]
    remaining = json.loads(state.read_text(encoding="utf-8"))
    assert "anthropic" not in remaining["paused"]
    assert "manual-provider" in remaining["paused"]
    assert "dispatch_pause" in remaining
    r = _run(ws, "unpause")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[-2:] == [
        "unpaused manual-provider (manual, set by operator)",
        "dispatch resumed (set by operator)",
    ]
    remaining = json.loads(state.read_text(encoding="utf-8"))
    assert remaining["paused"] == {}
    assert "dispatch_pause" not in remaining
    r = _run(ws, "unpause")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[-1:] == ["nothing paused"]
    assert marker.exists()
