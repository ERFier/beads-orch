"""The loop starts a ready ticket despite a stale agent hold, and says why it waits (ae84)."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from beads_orch.app.loop import run
from beads_orch.app.pipeline import run as pipeline
from beads_orch.platform.config import C

pytestmark = pytest.mark.component("dispatch")

DB = "csaf-toolkit"


def _setup(workspace, monkeypatch):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    monkeypatch.chdir(ws.sys)
    monkeypatch.setattr("beads_orch.app.loop.order.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.loop.recovery.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.loop.merges.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: [DB])
    monkeypatch.setattr(pipeline, "prune_agent_holds", lambda: None)  # DB has a pipeline here
    tid = ws.bd(
        DB,
        "create",
        "Ready",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        '{"test": "true"}',
    )["id"]
    return ws, tid


def test_dispatch_stale_agent_hold_does_not_stop_a_ready_ticket(workspace, monkeypatch, capsys):
    """Plan waited for a change slot (no `command:` step) but left a hold: the sweep drops it."""
    ws, tid = _setup(workspace, monkeypatch)
    pipeline._agent_hold.add((DB, pipeline.CHANGE))
    run.run(once=True)
    out = capsys.readouterr().out
    assert "dispatch: dropped a stale agent block" in out
    assert pipeline.agent_block_reason() is None
    assert ws.issues(DB)[tid]["status"] != "open"  # it was started
    assert not (C.data / "dispatch-refusal.json").exists()


def test_dispatch_live_hold_is_named_in_the_log_and_the_refusal_file(
    workspace, monkeypatch, capsys
):
    ws, tid = _setup(workspace, monkeypatch)
    monkeypatch.setattr(pipeline, "sweep_agent_holds", lambda s, owned: [])
    pipeline._agent_hold.add((DB, pipeline.CHANGE))
    run.run(once=True)
    out = capsys.readouterr().out
    assert f"dispatch: {tid} not started: agent hold of pipeline {DB}" in out
    row = json.loads((C.data / "dispatch-refusal.json").read_text())
    assert row["ticket"] == tid and "agent hold of pipeline" in row["reason"]
    assert ws.issues(DB)[tid]["status"] == "open"


def test_dispatch_live_refusal_is_shown_by_status_and_queue_all(workspace, monkeypatch, capsys):
    ws, tid = _setup(workspace, monkeypatch)
    monkeypatch.setattr(pipeline, "sweep_agent_holds", lambda s, owned: [])
    pipeline._agent_hold.add((DB, pipeline.CHANGE))
    run.run(once=True)
    assert ws.issues(DB)[tid]["status"] == "open"
    line = f"Not starting: {tid} is dispatchable but refused: agent hold of pipeline {DB}"
    for argv in (["status"], ["queue", "--all"]):
        # a process: the refusal file is what it reads; stdout kept apart from stderr
        r = subprocess.run(
            [sys.executable, "-m", "beads_orch", *argv],
            cwd=ws.sys,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        assert r.returncode == 0, r.stderr
        assert line in r.stdout
