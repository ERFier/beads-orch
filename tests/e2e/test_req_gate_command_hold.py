"""REQ-31 (h): a ticket held because its gate command was not stored is not dispatched."""

from __future__ import annotations

import pytest

from tests.e2e.test_flow import _state_ticket, log

pytestmark = pytest.mark.component("dispatch")


def test_req31_h_held_ticket_is_not_dispatched(workspace, monkeypatch):
    """A ticket the plan step held (gate command not stored) is not dispatched while it waits."""
    monkeypatch.setenv("ORCH_FAKE_BD_NO_METADATA", "1")
    ws = workspace()
    db = "csaf-toolkit"
    epic = ws.bd(db, "create", "Change", "-t", "epic")["id"]
    plan = ws.bd(
        db, "create", "Plan measure", "-t", "task", "-l", "role:plan", "--parent", epic, "-p", "1"
    )["id"]
    out = ws.orch("run", "--max", "1")  # the plan ticket is the one dispatch
    kids = [i for i in ws.issues(db) if i.startswith(epic + ".") and i != plan]
    assert kids and ws.issues(db)[plan]["status"] == "closed"
    for i in kids:
        assert f"{i}: gate command not stored (no metadata); held" in out
    ws.orch("run", "--once")  # a further pass: nothing is ready, the held tickets stay
    for i in kids:
        row = ws.issues(db)[i]
        assert "needs-human" in row["labels"] and row["status"] == "open"
        assert "Gate command not stored (no metadata)." in row["notes"]
        assert (_state_ticket(ws, db, i) or {}).get("attempts", 0) == 0
        assert not [b for b in log(ws, "csaf-toolkit", "branch", "--format=%(refname:short)").split()
                    if b.startswith("feature/" + i)]  # fmt: skip
