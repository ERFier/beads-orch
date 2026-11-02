"""A bug batch from the ranking runs on `fix/bugs-<name>` and is merged once (ADR-0097)."""

from __future__ import annotations

import json

import pytest

from tests.e2e.test_candidate_ranking import CANDIDATES_CFG, RANK_ROLE, SYS
from tests.e2e.test_flow_change_integration import REPO, _configure, _git, _parents, _rev, _state

BATCH = "gate-bugs"
BRANCH = f"fix/bugs-{BATCH}"


@pytest.fixture(autouse=True)
def _python_bd(monkeypatch):
    """Only the Python fake `bd` reparents with `update --parent` (the Go fake cannot)."""
    monkeypatch.setenv("ORCH_TEST_FAKE_BD", "python")


def _bug(ws, title):
    return ws.bd(
        REPO,
        "create",
        title,
        "-t",
        "bug",
        "-l",
        "backlog,role:impl-simple",
        "-d",
        "Found while working on x-1.",
    )["id"]


def test_req505_req506_bug_batch_merged_once(workspace, monkeypatch, tmp_path):
    ws = workspace(extra_roles=RANK_ROLE + CANDIDATES_CFG.format(n=2))
    _configure(ws)
    bugs = [_bug(ws, "Gate bug one"), _bug(ws, "Gate bug two")]
    scenario = tmp_path / "rank.json"
    scenario.write_text(
        json.dumps(
            {
                "status": "done",
                "summary": "bugs",
                "batches": [],
                "housekeeping": [],
                "bug_batches": [{"name": BATCH, "bugs": bugs, "reason": "one gate"}],
            }
        )
    )
    monkeypatch.setenv("FAKE_RANK_RESULT", str(scenario))
    ws.bd(SYS, "create", "Rank", "-t", "chore", "-l", "role:rank")
    develop = _rev(ws, "develop")

    epic = None
    for _ in range(30):
        ws.orch("run", "--once")
        found = [
            i
            for i, x in ws.issues(REPO).items()
            if x["issue_type"] == "epic" and x["title"] == f"Bug batch {BATCH}"
        ]
        if found and "ready-to-merge" in ws.issues(REPO)[found[0]]["labels"]:
            epic = found[0]
            break
    assert epic, "the bug batch never reached its merge"

    # REQ-505: applied, both bugs below the epic, built and merged on the fix branch
    issues = ws.issues(REPO)
    assert _state(ws)["candidates"]["applied"] == [f"bugs:{BATCH}"]
    for b in bugs:
        assert issues[b]["status"] == "closed"
        assert issues[b].get("parent") == epic
    assert _rev(ws, "develop") == develop
    assert _git(ws, "merge-base", "--is-ancestor", develop, BRANCH) == ""
    fix_log = _git(ws, "log", "--first-parent", "--format=%s", BRANCH)
    assert fix_log.count(f"into {BRANCH}") == 2

    # REQ-506: only the epic waits for approval; one approval, one merge commit on develop
    waiting = [i for i, x in issues.items() if "ready-to-merge" in x["labels"]]
    assert waiting == [epic]
    head = _rev(ws, BRANCH)
    ws.approve_and_run(epic)
    assert _git(ws, "rev-list", "--count", "--first-parent", f"{develop}..develop") == "1"
    assert _parents(ws, "develop") == [develop, head]
    assert _git(ws, "rev-parse", "develop^{tree}") == _git(ws, "rev-parse", f"{head}^{{tree}}")
    for b in bugs:
        assert _git(ws, "show", f"develop:fake-change-{b}.txt").strip() == b
    assert ws.issues(REPO)[epic]["status"] == "closed"
