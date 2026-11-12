"""REQ-156 (a), (b), (e): the active pipeline proposal waits for `orch approve`."""

from __future__ import annotations

import pytest

from beads_orch.app import approval, gitops
from beads_orch.app import dispatch as app_dispatch
from beads_orch.app.loop import merges
from beads_orch.core.dispatch import Candidate

pytestmark = pytest.mark.req("REQ-156")

DB = "db"


def state(human="approve-proposal", run="running", ticket="t-1"):
    return {
        "tickets": {f"{DB}:t-1": {"human_approval": human}},
        "pipeline": {DB: {"state": run, "proposal": {"ticket": ticket, "folder": "f"}}},
    }


@pytest.mark.parametrize(
    ("value", "want"),
    [
        ("approve-proposal", "approve-proposal"),
        ("", None),
        (None, None),
        (3, None),
        (["x"], None),
    ],
)
def test_forced_values(value, want):
    assert approval.forced(state(human=value), DB, "t-1") == want


def test_forced_missing_entries():
    assert approval.forced({}, DB, "t-1") is None
    assert approval.forced({"tickets": []}, DB, "t-1") is None
    assert approval.forced({"tickets": {f"{DB}:t-1": "x"}}, DB, "t-1") is None
    assert approval.forced({"tickets": {}}, DB, "t-1") is None


@pytest.fixture
def held(monkeypatch):
    out = {"labels": [], "notes": [], "logs": []}
    monkeypatch.setattr(approval, "mode", lambda db: "policy")

    def boom(*a, **k):
        raise AssertionError("no policy decision for a forced ticket")

    monkeypatch.setattr(approval, "evaluate", boom)
    monkeypatch.setattr(gitops, "label_add", lambda db, tid, lab: out["labels"].append(lab))
    monkeypatch.setattr(gitops, "notify_event", lambda *a, **k: out["notes"].append(a[1]))
    monkeypatch.setattr("beads_orch.app.gitops.log", out["logs"].append)
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", out["logs"].append)
    monkeypatch.setattr("beads_orch.app.gitops.log", out["logs"].append)
    monkeypatch.setattr(gitops, "change_epic", lambda *a: None)
    return out


def test_forced_ticket_holds_under_policy(held):
    i = {"id": "t-1", "title": "Propose b"}
    assert gitops.hold_for_approval(DB, i, state()) == (True, None)
    assert held["labels"] == ["ready-to-merge"]
    assert "→ orch approve t-1" in held["notes"][0]
    assert held["logs"] == [
        "t-1: ready to merge, waiting for approval (pipeline step approve-proposal)"
    ]


def test_forced_ticket_holds_with_approval_off(held, monkeypatch):
    monkeypatch.setattr(approval, "mode", lambda db: False)
    assert gitops.hold_for_approval(DB, {"id": "t-1"}, state())[0] is True


def test_unforced_ticket_unchanged(held, monkeypatch):
    monkeypatch.setattr(approval, "mode", lambda db: False)
    assert gitops.hold_for_approval(DB, {"id": "t-1"}, state(human=""))[0] is False


def test_merge_pending_ready_skips_forced(monkeypatch):
    row = {"id": "t-1", "labels": ["ready-to-merge"]}
    monkeypatch.setattr("beads_orch.app.loop.order.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.loop.recovery.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.loop.merges.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.loop.order.open_issues", lambda db: [row])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.open_issues", lambda db: [row])
    monkeypatch.setattr("beads_orch.app.loop.recovery.open_issues", lambda db: [row])
    monkeypatch.setattr("beads_orch.app.loop.merges.open_issues", lambda db: [row])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.has_label", lambda db, x, lab: True)
    monkeypatch.setattr("beads_orch.app.loop.merges.has_label", lambda db, x, lab: True)
    monkeypatch.setattr(approval, "mode", lambda db: False)

    def boom(*a, **k):
        raise AssertionError("must not merge")

    monkeypatch.setattr("beads_orch.app.loop.merges.do_merge", boom)
    monkeypatch.setattr("beads_orch.app.loop.merges.ticket_base", lambda db, x, s: "main")
    merges._merge_pending_ready(state())


def cand(tid):
    return Candidate(DB, {"id": tid}, "r", "work", 0, None)


def test_stage_of_active_proposal():
    assert app_dispatch.stage(cand("t-1"), state(), []) == 3
    assert app_dispatch.stage(cand("t-1")._replace(kind="review"), state(), []) == 1


@pytest.mark.parametrize("bad", ["--all", "", "a b", 5, None])
def test_stage_ignores_malformed_proposal_id(bad):
    assert app_dispatch.stage(cand("--all"), state(ticket=bad), []) == 4


def test_stage_ignores_done_run_and_other_shapes():
    assert app_dispatch.stage(cand("t-1"), state(run="done"), []) == 4
    for pipe in ({}, {DB: []}, {DB: {"proposal": "x"}}, []):
        assert app_dispatch.stage(cand("t-1"), {"pipeline": pipe}, []) == 4


def test_planted_ticket_by_title_is_not_the_proposal():
    c = Candidate(
        DB,
        {"id": "t-9", "title": "Propose b", "labels": ["role:propose"]},
        "propose",
        "work",
        0,
        None,
    )
    assert app_dispatch.stage(c, state(), []) == 4
