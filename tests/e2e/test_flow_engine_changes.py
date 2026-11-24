"""End to end: the flow engine drives an OpenSpec change with an integration branch (REQ-688).

Plan, member tickets, archive ticket and change merge run with the fakes (the setup of
tests/e2e/test_req_change_merge.py); the `UnitTransitioned` sequences of the change and of the
archive come from the outbox, and the journal holds no `flow-drift` line.
"""

from __future__ import annotations

import pytest

from tests.e2e.test_flow_change_integration import (
    BRANCH,
    KEY,
    REPO,
    _configure,
    _drive_to_epic,
    _git,
    _plan,
    _state,
)
from tests.e2e.test_flow_engine import _drift_lines, _sequences

pytestmark = pytest.mark.component("change")


def test_req688_openspec_change_end_to_end(workspace):
    ws = workspace()
    _configure(ws)
    toml = ws.sys / "orch.toml"  # the change security review is not the subject here
    toml.write_text(
        toml.read_text(encoding="utf-8").replace(
            'security_review_role = "security-review"', 'security_review_role = ""'
        ),
        encoding="utf-8",
    )
    _git(ws, "commit", "-qam", "No security review", repo="sys")
    _plan(ws)
    develop = _git(ws, "rev-parse", "develop")
    epic = _drive_to_epic(ws)
    eid = epic["id"]
    assert "ready-to-merge" in epic["labels"] and epic["status"] != "closed"

    out = ws.approve_and_run(eid)

    assert f"merged into {REPO}/develop" in out
    assert "flow drift:" not in out
    issues = ws.issues(REPO)
    assert issues[eid]["status"] == "closed"
    assert _state(ws)["specs"][KEY]["change_merge"] == "merged"
    assert _state(ws)["specs"][KEY]["done"] is True
    assert _git(ws, "rev-list", "--count", "--first-parent", f"{develop}..develop") == "1"
    assert _git(ws, "branch", "--list", BRANCH) == ""

    seq = _sequences(ws)
    unit = KEY
    assert seq[f"change:{unit}"] == [
        ("plan", "tickets"),
        ("tickets", "archive"),
        ("archive", "change-merge"),
        ("change-merge", "done"),
    ]
    assert seq[f"archive:{unit}"] == [("start", "run"), ("run", "merge"), ("merge", "archived")]
    assert _drift_lines(ws) == []
