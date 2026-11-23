"""REQ-410, REQ-411, REQ-413: the loop continues from the shared record in Beads (ADR-0081)."""

from __future__ import annotations

import json

import pytest

from tests.integration.test_req_gate_rerun import _docs_ticket, _once_fail

pytestmark = pytest.mark.component("tracker")


def _state_file(ws):
    return ws.sys / ".orchestra" / "state.json"


def _record(ws, tid):
    """The shared record in Beads: `bd show --json` metadata.orch."""
    shown = ws.bd("csaf-toolkit", "show", tid, "--json")
    raw = (shown[0] if isinstance(shown, list) else shown)["metadata"]["orch"]
    return json.loads(raw) if isinstance(raw, str) else raw


def test_req411_counters_survive_lost_state(workspace, tmp_path):
    ws = workspace()
    tid = _docs_ticket(ws, _once_fail(tmp_path, "attempt-once"))
    key = f"csaf-toolkit:{tid}"

    ws.orch("run", "--once", "--max", "1")  # one attempt, which fails the gate
    local = json.loads(_state_file(ws).read_text())["tickets"][key]
    assert local["attempts"] == 1 and local["branch"]
    record = _record(ws, tid)
    assert record["v"] == 1 and record["attempts"] == 1 and record["branch"] == local["branch"]
    assert "ready-to-merge" not in ws.issues("csaf-toolkit")[tid]["labels"]

    state = json.loads(_state_file(ws).read_text())
    del state["tickets"], state["reviews"]
    _state_file(ws).write_text(json.dumps(state), encoding="utf-8")

    ws.orch("run", "--once", "--max", "1")  # the second attempt passes the gate
    resumed = json.loads(_state_file(ws).read_text())["tickets"][key]
    assert resumed["branch"] == local["branch"]
    assert resumed["attempts"] == 1  # counted from Beads, not restarted at 0
    assert any("Attempt with" in h for h in resumed["history"])
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]

    out = ws.approve_and_run(tid)
    assert "merged into" in out
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"
    final = _record(ws, tid)
    assert final["v"] == 1 and final["attempts"] == 1 and final["branch"] == local["branch"]
