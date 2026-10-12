from __future__ import annotations

import pytest


@pytest.mark.e2e
def test_general_answer_in_single_repo_labels_decision_ticket_arch(workspace):
    ws = workspace(single=True)
    tid = ws.bd("app", "create", "Blocked", "-t", "task", "-d", "x")["id"]
    ws.orch("ask", "--blocks", tid, "--question", "Q?", "--answerer", "opus", "--db", "app")
    ws.orch("run", "--once")
    decisions = [
        x for x in ws.issues("app").values() if x["title"].startswith("Document decision from ")
    ]
    assert len(decisions) == 1
    assert "role:arch" in decisions[0]["labels"]
    assert "branch:docs" in decisions[0]["labels"]
    for issue in ws.issues("app").values():
        assert "role:system-arch" not in issue["labels"]
