"""REQ-221, REQ-222, REQ-223: the resolution ticket of a base conflict on an integration branch.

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
