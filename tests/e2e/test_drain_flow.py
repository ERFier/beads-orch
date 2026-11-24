"""REQ-646: a drain lets started work finish and starts no new change (fake `bd`, fake agent)."""

from __future__ import annotations

import json
import re

import pytest

from tests.e2e import test_pipeline_propose as propose
from tests.e2e.test_candidate_ranking import CANDIDATES_CFG, RANK_ROLE, SYS
from tests.e2e.test_flow_change_integration import (
    REPO,
    _configure,
    _drive,
    _plan,
    _titled,
)

pytestmark = pytest.mark.component("dispatch")

STATUS_COMPLETE = re.compile(r"^Drained since \d{4}-\d\d-\d\d \d\d:\d\d \(local\)$", re.M)


def _status_of(ws) -> dict[str, str]:
    return {i: x["status"] for i, x in ws.issues(REPO).items()}


def test_req646_reviews_merges_and_a_planned_change_finish_while_new_work_waits(workspace):
    """Scenarios "Reviews and merges continue", "Planned change finishes" and "Drained"."""
    ws = workspace()
    _configure(ws)
    merging = ws.bd(
        REPO,
        "create",
        "B",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-p",
        "1",
        "--metadata",
        '{"test": "true"}',
    )["id"]
    ws.orch("run", "--once")  # B is implemented, reviewed and waits for approval
    assert "ready-to-merge" in ws.issues(REPO)[merging]["labels"]
    new = ws.bd(
        REPO,
        "create",
        "C",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-p",
        "1",
        "--metadata",
        '{"test": "true"}',
    )["id"]
    ws.orch("drain", "--reason", "maintenance")
    ws.orch("approve", merging)
    first = ws.orch("run", "--once")
    assert first.count("drain: started") == 1
    assert _status_of(ws)[merging] == "closed"
    assert _status_of(ws)[new] == "open"

    _plan(ws)  # a planned change holds a change slot: its member tickets still start
    _drive(ws)
    assert _status_of(ws)[new] == "open"
    assert any(x["status"] == "closed" for x in _titled(ws, "Implement spec task").values())
    assert re.search(r"^Draining \(set by \S+ since .*, maintenance\): \d+ started units left$",
                     ws.orch("status"), re.M)  # fmt: skip


def test_req646_a_drain_with_nothing_started_completes_once(workspace):
    """Scenario "Drained": the log line comes once and `orch status` says since when."""
    ws = workspace()
    new = ws.bd(
        REPO,
        "create",
        "C",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-p",
        "1",
        "--metadata",
        '{"test": "true"}',
    )["id"]
    ws.orch("drain")
    out = ws.orch("run", "--once")
    assert out.count("drain: started") == 1
    assert out.count("drain complete: nothing started remains") == 1
    assert STATUS_COMPLETE.search(ws.orch("status"))
    again = ws.orch("run", "--once")
    assert "drain complete" not in again
    assert _status_of(ws)[new] == "open"

    ws.orch("undrain")
    ws.orch("run", "--once")
    assert _status_of(ws)[new] != "open"


def test_req646_plan_waits_with_drain_and_continues_after_undrain(workspace):
    """Scenario "No new change", the `plan` step."""
    ws = propose._setup(workspace, steps=["propose", "plan"])
    a = propose._candidate(ws, "first")
    propose._rank(ws, ("b", [a]))
    ws.orch("run", "--once")
    propose._request(ws, 1, "b")
    ws.orch("run", "--once")
    tid, _ = propose._proposal(ws)
    propose._pump(ws, lambda: "ready-to-merge" in propose._labels(ws, tid))
    ws.orch("drain")
    out = ws.orch("approve", tid, check=False) + ws.orch("run", "--once")
    out += ws.orch("run", "--once")
    assert "plan waiting: drain" in out
    assert not propose._titled(ws, "Plan:")
    assert propose._entry(ws)["steps"][propose._entry(ws)["index"]] == "plan"

    ws.orch("undrain")
    propose._pump(ws, lambda: propose._titled(ws, "Plan:"))
    assert propose._entry(ws)["plan"] in propose._titled(ws, "Plan:")


@pytest.fixture
def _python_bd(monkeypatch):
    """Only the Python fake `bd` reparents with `update --parent` (the Go fake cannot)."""
    monkeypatch.setenv("ORCH_TEST_FAKE_BD", "python")


def test_req646_a_ranked_bug_batch_is_not_applied_while_drained(
    workspace, monkeypatch, tmp_path, _python_bd
):
    """Scenario "No new change", the bug batch key."""
    ws = workspace(extra_roles=RANK_ROLE + CANDIDATES_CFG.format(n=1))
    _configure(ws)
    bugs = [
        ws.bd(
            REPO, "create", f"Gate bug {n}", "-t", "bug", "-l", "backlog,role:impl-simple",
            "-d", "Found while working on x-1.",
        )["id"]
        for n in ("one", "two")
    ]  # fmt: skip
    scenario = tmp_path / "rank.json"
    scenario.write_text(
        json.dumps(
            {
                "status": "done",
                "summary": "bugs",
                "bug_batches": [{"name": "gate-bugs", "bugs": bugs, "reason": "one gate"}],
            }
        )
    )
    monkeypatch.setenv("FAKE_RANK_BUGS_RESULT", str(scenario))
    ws.bd(SYS, "create", "Rank", "-t", "chore", "-l", "role:rank")
    ws.orch("run", "--once", "--max", "1")  # the ranking ticket only: the bugs wait
    assert json.loads((ws.sys / ".orchestra" / "state.json").read_text()).get("candidates")
    ws.orch("drain")
    ws.orch("candidates")  # accept works on the rows this command last showed
    out = ws.orch("candidates", "accept", "all", check=False)
    assert "skipped" in out
    assert not [x for x in ws.issues(REPO).values() if x["title"] == "Bug batch gate-bugs"]
    state = json.loads((ws.sys / ".orchestra" / "state.json").read_text())
    assert "bugs:gate-bugs" not in state["candidates"].get("applied", [])

    ws.orch("undrain")
    ws.orch("candidates")
    ws.orch("candidates", "accept", "all")
    assert [x for x in ws.issues(REPO).values() if x["title"] == "Bug batch gate-bugs"]
