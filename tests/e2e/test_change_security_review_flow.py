"""A change with a security-sensitive ticket through the change security review (ADR-0165)."""

from __future__ import annotations

import json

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

pytestmark = pytest.mark.component("change")


def _members(ws):
    return _titled(ws, "Implement spec task")


@pytest.mark.req("REQ-704", "REQ-705", "REQ-706", "REQ-707", "REQ-708", "REQ-709", "REQ-710")
def test_req704_change_security_review_flow(workspace, monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_CHANGE_SECURITY_REJECT", "1")
    sec_log = tmp_path / "change-security.jsonl"
    monkeypatch.setenv("FAKE_CHANGE_SECURITY_LOG", str(sec_log))
    ws = workspace()
    _configure(ws)
    _plan(ws)
    labelled = None
    child = None
    epic = None
    for _ in range(120):
        # one ticket per pass until the label is set, so no member is worked before it
        ws.orch("run", "--once", *(() if labelled else ("--max", "1")))
        if labelled is None:
            members = _members(ws)
            if members:
                current = ws.issues(REPO)
                open_fresh = sorted(
                    i for i in members if current[i]["status"] == "open" and f"{i}.1" not in current
                )
                if open_fresh:
                    labelled = open_fresh[0]
                    ws.bd(REPO, "label", "add", labelled, "security-sensitive")
        if labelled and child is None and f"{labelled}.1" in ws.issues(REPO):
            # a replan child of the member (`<member>.N`), not in the change record
            child = ws.bd(
                REPO,
                "create",
                "Replan child",
                "-t",
                "task",
                "--parent",
                labelled,
                "--no-inherit-labels",
                "-l",
                "role:impl-simple,security-sensitive",
                "-d",
                "Covers REQ-9876.\n\nTEST: true",
            )["id"]
        epic = ws.issues(REPO).get(_state(ws)["specs"][KEY].get("epic") or "")
        if epic and "ready-to-merge" in epic["labels"] and epic["status"] != "closed":
            ws.approve_and_run(epic["id"])
        if _state(ws)["specs"][KEY].get("done"):
            break
    assert labelled and child and _state(ws)["specs"][KEY].get("done") is True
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
    assert "security-sensitive" in issues[labelled]["labels"]
    review = issues[f"{labelled}.1"]
    assert review["title"] == f"Review {issues[labelled]['title']}"
    assert "role:review" in review["labels"]
    # the replan child kept the normal review too, and the change review covers it
    child_review = next(
        x for i, x in issues.items() if x["title"] == "Review Replan child" and i.startswith(child)
    )
    assert "role:review" in child_review["labels"]
    assert not any(
        "role:security-review" in x["labels"] and x["title"].startswith("Review ")
        for x in issues.values()
    )
    for r in reviews.values():
        assert child in r["description"] and "REQ-9876" in r["description"]
    # the change security reviewer's integration-branch diff contains the child's own file
    logged = [json.loads(x) for x in sec_log.read_text(encoding="utf-8").splitlines()]
    assert {x["ticket"] for x in logged} >= set(reviews)
    for entry in logged:
        assert f"fake-change-{child}.txt" in entry["files"]
