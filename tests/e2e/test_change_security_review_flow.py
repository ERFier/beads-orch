"""A change with a security-sensitive ticket through the change security review (ADR-0165)."""

from __future__ import annotations

import pytest

from tests.e2e.test_flow_change_integration import (
    KEY,
    REPO,
    _configure,
    _git,
    _plan,
    _state,
    _titled,
)


def _members(ws):
    return _titled(ws, "Implement spec task")


@pytest.mark.req("REQ-704", "REQ-705", "REQ-706", "REQ-707", "REQ-708", "REQ-709", "REQ-710")
def test_req704_change_security_review_flow(workspace, monkeypatch):
    monkeypatch.setenv("FAKE_CHANGE_SECURITY_REJECT", "1")
    ws = workspace()
    _configure(ws)
    _plan(ws)
    labelled = None
    epic = None
    for _ in range(60):
        ws.orch("run", "--once")
        if labelled is None:
            members = _members(ws)
            if members:
                labelled = sorted(members)[0]
                ws.bd(REPO, "label", "add", labelled, "security-sensitive")
        epic = ws.issues(REPO).get(_state(ws)["specs"][KEY].get("epic") or "")
        if epic and "ready-to-merge" in epic["labels"] and epic["status"] != "closed":
            ws.approve_and_run(epic["id"])
        if _state(ws)["specs"][KEY].get("done"):
            break
    assert labelled and _state(ws)["specs"][KEY].get("done") is True
    assert _state(ws)["specs"][KEY]["change_merge"] == "merged"

    issues = ws.issues(REPO)
    reviews = _titled(ws, "Security review of change")
    rounds = sorted(x["title"].rsplit("(round ", 1)[1] for x in reviews.values())
    assert rounds == ["1)", "2)"]
    assert all(x["status"] == "closed" for x in reviews.values())
    round2 = next(i for i, x in reviews.items() if x["title"].endswith("(round 2)"))
    assert len(_titled(ws, "Plan fixes for the security findings")) == 1
    archive = [i for i, x in issues.items() if x["title"].startswith("Archive")]
    assert len(archive) == 1
    # the archive ticket was filed only after round 2 (tickets are numbered in filing order)
    assert int(archive[0].rsplit(".", 1)[1]) > int(round2.rsplit(".", 1)[1])
    assert _git(ws, "branch", "--list", "feature/add-json-export") == ""
    # the security-sensitive ticket kept its normal review, with role:review
    review = issues[f"{labelled}.1"]
    assert review["title"] == f"Review {issues[labelled]['title']}"
    assert "role:review" in review["labels"]
