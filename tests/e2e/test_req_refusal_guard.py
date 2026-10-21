"""REQ-13: dispatcher commands are refused inside an agent run (ADR-0007 Decision 4)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest

from tests.conftest import Workspace

MESSAGE = "dispatcher commands are not available inside an agent run"
WRITES = {"create", "update", "close", "label", "dep"}

MARKER_PLUGIN = """
import os
from pathlib import Path
Path(os.environ["PLUGIN_MARKER"]).write_text("imported")
"""


def _orch(ws, *args, cwd=None):
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", *args],
        cwd=cwd or ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return r


def _bd_writes(log):
    if not log.exists():
        return []
    calls = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines() if x.strip()]
    return [c for c in calls if WRITES & set(c["argv"])]


def _guarded_workspace(workspace, tmp_path, monkeypatch):
    ws = workspace(plugin_files=["plugins/marker.py"])
    (ws.sys / "plugins").mkdir()
    (ws.sys / "plugins" / "marker.py").write_text(MARKER_PLUGIN)
    marker = tmp_path / "plugin-marker"
    log = tmp_path / "bd.log"
    monkeypatch.setenv("PLUGIN_MARKER", str(marker))
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    return ws, marker, log


def _assert_refused(ws, marker, log, config_for_cli):
    data = ws.sys / ".orchestra"
    before = sorted(p.name for p in data.glob("*")) if data.exists() else []
    for args in (["approve", "x"], ["--config", str(config_for_cli), "run", "--once"]):
        r = _orch(ws, *args)
        assert r.returncode == 2, (args, r.stdout, r.stderr)
        assert MESSAGE in r.stderr
        assert r.stdout == ""
    assert _bd_writes(log) == []
    assert not (data / "orch.lock").exists()
    assert not (data / "state.json").exists()
    after = sorted(p.name for p in data.glob("*")) if data.exists() else []
    assert after == before
    assert not marker.exists()


def test_req13_a_refused_with_own_config(workspace, tmp_path, monkeypatch):
    ws, marker, log = _guarded_workspace(workspace, tmp_path, monkeypatch)
    cfg = ws.sys / "orch.toml"
    monkeypatch.setenv("ORCH_AGENT_CONFIG", str(cfg))
    _assert_refused(ws, marker, log, cfg)


@pytest.mark.parametrize("cmd", ["run", "plan", "approve", "answer", "notify"])
def test_req13_a_every_refused_command(workspace, tmp_path, monkeypatch, cmd):
    ws, marker, log = _guarded_workspace(workspace, tmp_path, monkeypatch)
    monkeypatch.setenv("ORCH_AGENT_CONFIG", str(ws.sys / "orch.toml"))
    args = {
        "run": ["run", "--once"],
        "plan": ["plan", "x"],
        "approve": ["approve", "x"],
        "answer": ["answer", "x", "y"],
        "notify": ["notify"],
    }[cmd]
    r = _orch(ws, *args)
    # a parser error (also exit 2) would not carry the refusal message
    assert r.returncode == 2, r.stderr
    assert MESSAGE in r.stderr, r.stderr
    assert not marker.exists()
    assert _bd_writes(log) == []


def test_req13_b_refused_through_symlink(workspace, tmp_path, monkeypatch):
    ws, marker, log = _guarded_workspace(workspace, tmp_path, monkeypatch)
    link = tmp_path / "link.toml"
    try:
        link.symlink_to(ws.sys / "orch.toml")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks need privileges on this platform")
    monkeypatch.setenv("ORCH_AGENT_CONFIG", str(link))
    _assert_refused(ws, marker, log, ws.sys / "orch.toml")


def test_req13_c_other_workspace_runs_normally(workspace, tmp_path, monkeypatch):
    ws = workspace()
    other_root = tmp_path / "ws2"
    shutil.copytree(ws.root, other_root)
    other = Workspace(other_root)
    monkeypatch.setenv("ORCH_AGENT_CONFIG", str(ws.sys / "orch.toml"))
    r = _orch(other, "run", "--once")
    # preflight failures are printed on stdout, so both streams belong in the message
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert MESSAGE not in r.stderr, (r.stdout, r.stderr)
    assert not (ws.sys / ".orchestra" / "state.json").exists()


def test_req13_d_status_still_works(workspace, monkeypatch):
    ws = workspace()
    expected = _orch(ws, "status")
    assert expected.returncode == 0
    monkeypatch.setenv("ORCH_AGENT_CONFIG", str(ws.sys / "orch.toml"))
    r = _orch(ws, "status")
    assert r.returncode == 0, r.stderr
    assert "== " in r.stdout
    assert r.stdout == expected.stdout
    assert MESSAGE not in r.stderr


@pytest.mark.parametrize("name", ["missing.toml", "dir-as-config"])
def test_req13_e_unusable_agent_config_is_not_refused(workspace, tmp_path, monkeypatch, name):
    ws = workspace()
    target = tmp_path / name
    if name == "dir-as-config":
        target.mkdir()
    monkeypatch.setenv("ORCH_AGENT_CONFIG", str(target))
    r = _orch(ws, "run", "--once")
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert MESSAGE not in r.stderr, (r.stdout, r.stderr)


def test_req13_e_empty_agent_config_is_not_refused(workspace, monkeypatch):
    ws = workspace()
    monkeypatch.setenv("ORCH_AGENT_CONFIG", "")
    r = _orch(ws, "run", "--once")
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert MESSAGE not in r.stderr, (r.stdout, r.stderr)


def test_req13_refusal_is_not_applied_to_other_commands(workspace, monkeypatch):
    ws = workspace()
    monkeypatch.setenv("ORCH_AGENT_CONFIG", str(ws.sys / "orch.toml"))
    r = _orch(ws, "pending")
    assert r.returncode == 0, r.stderr
    assert MESSAGE not in r.stderr
    assert os.environ["ORCH_AGENT_CONFIG"]


@pytest.mark.parametrize(
    "args",
    [
        ["unpause"],
        ["unpause", "anthropic"],
        pytest.param(["approve", "x"], marks=pytest.mark.req("REQ-184")),
    ],
    ids=str,
)
def test_req79_req184_e_refused_and_state_untouched(workspace, tmp_path, monkeypatch, args):
    ws, marker, log = _guarded_workspace(workspace, tmp_path, monkeypatch)
    state = ws.sys / ".orchestra" / "state.json"
    state.parent.mkdir(exist_ok=True)
    until = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    state.write_text(
        json.dumps({"paused": {"anthropic": {"until": until, "cls": "quota", "detail": "x"}}})
    )
    before = state.read_bytes()
    monkeypatch.setenv("ORCH_AGENT_CONFIG", str(ws.sys / "orch.toml"))
    r = _orch(ws, *args)
    assert r.returncode == 2, r.stderr
    assert MESSAGE in r.stderr
    assert r.stdout == ""
    assert state.read_bytes() == before
    assert not marker.exists()
    st = _orch(ws, "status")
    assert st.returncode == 0, st.stderr
    assert "anthropic" in st.stdout
