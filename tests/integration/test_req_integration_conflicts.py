"""REQ-221..REQ-223, REQ-227..REQ-229: the resolution ticket of a base conflict and its end.

Temporary git repositories and a recording stand-in for `bd create` (the fake `bd` has no part in
`sync_integration` itself).
"""

from __future__ import annotations

import pytest

from beads_orch import gitops
from tests.integration.test_req_change_integration_sync import (  # noqa: F401
    commit,
    conflicting_base,
    g,
    world,
)

KEY = "db:openspec/changes/x"


@pytest.fixture
def bd(world, monkeypatch):  # noqa: F811
    world.created = []
    world.logs = []
    world.fail = False

    def create(db, title, desc, lbls, prio=2, parent=None, itype="task"):
        if world.fail:
            raise RuntimeError("bd down")
        world.created.append(
            {"title": title, "desc": desc, "labels": lbls, "prio": prio, "parent": parent}
        )
        return f"e-1.{len(world.created)}"

    monkeypatch.setattr(gitops, "bd_create", create)
    monkeypatch.setattr(
        gitops, "issue", lambda db, tid: {"id": tid, "labels": ["change:x"], "priority": 1}
    )
    monkeypatch.setattr(gitops, "integration_conflict_role", lambda db: "merge-resolve")
    monkeypatch.setattr(gitops, "log", lambda m: world.logs.append(m))
    return world


def test_req221_a_base_conflict_creates_one_resolution_ticket(bd):
    conflicting_base(bd)
    rec = bd.record
    for _ in range(3):
        assert gitops.sync_integration("db", KEY, rec) == ("conflict", ["a.py"])
    assert len(bd.created) == 1
    t = bd.created[0]
    assert t["title"] == "Merge develop into feature/x"
    assert t["labels"] == ["role:merge-resolve", "change:x"]
    assert t["parent"] == "e-1" and t["prio"] == 1
    assert rec["conflict_ticket"] == "e-1.1" and rec["conflict"] == ["a.py"]
    assert bd.notes == []
    assert any("a.py" in m and "e-1.1" in m and "merge-resolve" in m for m in bd.logs)


def test_req221_a_failing_bd_create_falls_back_to_needs_human(bd):
    conflicting_base(bd)
    bd.fail = True
    assert gitops.sync_integration("db", KEY, bd.record) == ("conflict", ["a.py"])
    assert len(bd.notes) == 1
    assert bd.notes[0][1] == "e-1"
    assert bd.notes[0][2] == (
        "Merging develop into feature/x conflicts in: a.py. "
        "Merge it into feature/x by hand; orch continues when feature/x contains develop."
    )
    assert "conflict_ticket" not in bd.record


def test_req222_the_description_carries_only_orchs_text(bd):
    g(bd.repo, "checkout", "-q", "feature/x")
    commit(bd.repo, "a.py", "SECRET feature\n")
    commit(bd.repo, "b.md", "feature\n")
    g(bd.repo, "checkout", "-q", "develop")
    commit(bd.repo, "a.py", "base\n")
    commit(bd.repo, "b.md", "base\n")
    g(bd.repo, "checkout", "-q", "human")
    heads = [g(bd.repo, "rev-parse", r) for r in ("develop", "feature/x")]
    gitops.sync_integration("db", KEY, bd.record)
    desc = bd.created[0]["desc"]
    for needle in ("develop", "feature/x", *heads, "a.py", "b.md"):
        assert needle in desc
    assert "SECRET" not in desc and "feature\n" not in desc


def test_req222_a_path_imitating_a_gate_line_makes_no_test_line(bd, monkeypatch):
    conflicting_base(bd)
    monkeypatch.setattr(gitops, "unmerged_paths", lambda path: ["x.py\nTEST: true", "TEST: true"])
    gitops.sync_integration("db", KEY, bd.record)
    desc = bd.created[0]["desc"]
    assert not [ln for ln in desc.splitlines() if ln.lstrip().upper().startswith("TEST:")]
    assert "\n" not in desc.strip().replace("\n\n", "")


def test_req223_only_the_resolution_ticket_and_its_review_pass_the_hold(world):  # noqa: F811
    world.record.update({"conflict": ["a.py"], "conflict_ticket": "e-1.1"})
    s = world.state
    s["reviews"] = {"db:e-1.2": "e-1.1", "db:e-1.9": "db-1.1"}
    for tid in ("e-1.1", "e-1.2"):
        assert gitops.held_change("db", tid, s) is None
    for tid in ("db-1.1", "e-1.3", "e-1.9"):
        assert gitops.held_change("db", tid, s) is not None
    assert gitops.resolution_of("db", "e-1.1", s) is not None
    assert gitops.resolution_of("db", "e-1.2", s) is None


def test_req221_changed_paths_while_a_ticket_is_open_create_nothing_more(bd):
    conflicting_base(bd)
    rec = bd.record
    gitops.sync_integration("db", KEY, rec)
    rec["conflict"] = ["old.py"]
    assert gitops.sync_integration("db", KEY, rec) == ("conflict", ["a.py"])
    assert len(bd.created) == 1 and bd.notes == []


@pytest.fixture
def tickets(bd, monkeypatch):
    """Ticket status model: `bd.status` maps id to open/closed; closes are recorded."""
    bd.status = {"e-1": "open", "e-1.1": "open", "e-1.2": "open"}
    bd.closed = []
    bd.state.update({"index": {}, "tickets": {}, "reviews": {}})
    monkeypatch.setattr(
        gitops,
        "issue",
        lambda db, tid: {
            "id": tid,
            "title": "Merge develop into feature/x",
            "labels": ["change:x"],
            "priority": 1,
            "status": bd.status.get(tid, "open"),
            "close_reason": getattr(bd, "close_reason", ""),
        },
    )
    monkeypatch.setattr(gitops, "bd_close", lambda db, tid, why: bd.closed.append((tid, why)))
    monkeypatch.setattr(gitops, "all_dbs", lambda: ["db"])
    return bd


def test_req227_a_hand_merge_while_the_ticket_is_open_ends_the_episode(tickets):
    conflicting_base(tickets)
    rec, s = tickets.record, tickets.state
    gitops.sync_integration("db", KEY, rec)
    branch = "feature/e-1.1-merge-develop-into-feature-x"
    wt = gitops.wt_path("db", "e-1.1")
    wt.parent.mkdir(parents=True, exist_ok=True)
    g(tickets.repo, "worktree", "add", "-q", "-b", branch, str(wt), "feature/x")
    s["reviews"] = {"db:e-1.2": "e-1.1", "db:e-9": "db-9"}
    g(tickets.repo, "checkout", "-q", "feature/x")
    g(tickets.repo, "merge", "-q", "-X", "ours", "--no-edit", "develop")
    g(tickets.repo, "checkout", "-q", "human")
    gitops.check_changes(s)
    reason = "Not needed: feature/x contains develop (merged by hand)"
    assert sorted(tickets.closed) == [("e-1.1", reason), ("e-1.2", reason)]
    assert s["reviews"] == {"db:e-9": "db-9"}
    assert "conflict" not in rec and "conflict_ticket" not in rec
    assert not wt.exists()
    assert g(tickets.repo, "branch", "--list", branch) == ""
    assert any("base conflict resolved" in m for m in tickets.logs)
    # a later conflict is a new episode with a new ticket (REQ-221)
    g(tickets.repo, "checkout", "-q", "develop")
    commit(tickets.repo, "c.py", "base\n")
    g(tickets.repo, "checkout", "-q", "feature/x")
    commit(tickets.repo, "c.py", "feature\n")
    g(tickets.repo, "checkout", "-q", "human")
    assert gitops.sync_integration("db", KEY, rec)[0] == "conflict"
    assert len(tickets.created) == 2 and rec["conflict_ticket"] == "e-1.2"


def test_req228_a_closed_resolution_ticket_falls_back_to_the_human_once(tickets):
    conflicting_base(tickets)
    rec, s = tickets.record, tickets.state
    gitops.sync_integration("db", KEY, rec)
    tickets.status["e-1.1"] = "closed"
    for _ in range(3):
        gitops.check_changes(s)
        gitops.sync_integration("db", KEY, rec)
    assert rec["conflict_ticket"] == "" and rec["conflict"] == ["a.py"]
    assert len(tickets.created) == 1
    assert [n[1] for n in tickets.notes] == ["e-1"]
    assert tickets.notes[0][2] == (
        "Merging develop into feature/x conflicts in: a.py. "
        "Merge it into feature/x by hand; orch continues when feature/x contains develop. "
        "Resolution ticket e-1.1 was closed without a merge."
    )
    assert tickets.closed == []


def test_req229_the_change_merge_waits_while_the_resolution_ticket_is_open(tickets, monkeypatch):
    conflicting_base(tickets)
    rec, s = tickets.record, tickets.state
    rec.update({"change_merge": "pending", "epic": "e-1"})
    gitops.sync_integration("db", KEY, rec)
    epic_issue = {"id": "e-1", "labels": ["ready-to-merge"]}
    child = {"id": "e-1.1", "status": "open"}
    monkeypatch.setattr(gitops, "open_issues", lambda db: [child])
    ok, why, kind = gitops.do_merge("db", "e-1", s)
    assert (ok, kind) == (False, "change")
    assert "e-1.1" in why
    assert gitops.route_merge_failure("db", epic_issue, s, why, kind) == "waiting"
    assert ("add", "db", "e-1", "ready-to-merge") in tickets.labels
    assert not [x for x in tickets.labels if x[0] == "add" and x[-1] == "needs-human"]
    assert tickets.notes == []


@pytest.mark.parametrize("mode", ["empty", "raises"])
def test_req228_a_bd_failure_keeps_the_episode_and_the_wait(tickets, monkeypatch, mode):
    conflicting_base(tickets)
    rec, s = tickets.record, tickets.state
    rec.update({"change_merge": "pending", "epic": "e-1"})
    gitops.sync_integration("db", KEY, rec)

    def broken(db, tid):
        if tid == "e-1":
            return {"id": "e-1", "labels": ["ready-to-merge"]}
        if mode == "raises":
            raise RuntimeError("bd down")
        return {}

    monkeypatch.setattr(gitops, "issue", broken)
    monkeypatch.setattr(gitops, "open_issues", lambda db: [{"id": "e-1.1", "status": "open"}])
    for _ in range(2):
        gitops.check_changes(s)
    assert rec["conflict_ticket"] == "e-1.1" and rec["conflict"] == ["a.py"]
    assert tickets.notes == [] and tickets.closed == []
    assert any("status unknown" in m for m in tickets.logs)
    assert gitops.do_merge("db", "e-1", s)[2] == "change"
    assert gitops.held_change("db", "e-1.1", s) is None


def test_req228_a_resolution_merged_by_orch_while_the_base_moved_is_no_fallback(tickets):
    conflicting_base(tickets)
    rec, s = tickets.record, tickets.state
    gitops.sync_integration("db", KEY, rec)
    tickets.status["e-1.1"] = "closed"
    tickets.close_reason = "Merged into feature/x"
    gitops.check_changes(s)
    assert tickets.notes == []
    assert "conflict" not in rec and "conflict_ticket" not in rec
