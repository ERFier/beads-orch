"""A ticket its change cannot take is held once: one question, needs-human, no worktree/merge."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beads_orch.app import gitops
from beads_orch.app import merge as app_merge
from beads_orch.app import questions as app_questions
from beads_orch.platform.config import C

KEY = "db:openspec/changes/x"


class Env:
    def __init__(self, rows: dict[str, dict]) -> None:
        self.rows = rows
        self.asked: list = []
        self.held: list = []
        self.merged: list = []


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(C, "repos", {"db": {"base_branch": "develop"}}, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    e = Env({})

    def issue(db, tid):
        return e.rows.get(tid)

    def ask(request, blocked):
        e.asked.append(request)
        return ""

    def needs_human(db, tid, why, title=None):
        e.held.append(tid)
        e.rows[tid] = {**e.rows[tid], "labels": [*e.rows[tid].get("labels", []), "needs-human"]}

    monkeypatch.setattr(gitops, "issue", issue)
    monkeypatch.setattr(gitops, "needs_human", needs_human)
    monkeypatch.setattr(app_questions, "router", lambda: SimpleNamespace(ask=ask))
    monkeypatch.setattr(
        gitops,
        "question_repo",
        lambda: SimpleNamespace(questions=lambda db, tid: [q for q in e.asked if q.blocks == tid]),
    )
    monkeypatch.setattr(gitops, "ensure_integration", lambda *a, **k: True)
    monkeypatch.setattr(
        app_merge, "merge_ticket", lambda *a, **k: e.merged.append(a) or (True, "", "")
    )
    monkeypatch.setattr(gitops, "open_descendants", lambda *a: [])
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    monkeypatch.setattr(gitops, "movable", lambda *a: True)
    monkeypatch.setattr(
        gitops,
        "_worktree_of",
        lambda *a, **k: pytest.fail("worktree started for a held ticket"),
    )
    return e


def state(**rec) -> dict:
    base = {"integration": True, "epic": "db-1", "tickets": {}}
    return {"specs": {KEY: {**base, **rec}}}


def row(tid="db-5", parent="db-1", **kw) -> dict:
    return {"id": tid, "parent": parent, "labels": [], **kw}


def test_reparented_ticket_of_finished_change_asks_once(env):
    s = state(done=True)
    i = row()
    env.rows.update({"db-5": i, "db-1": {"id": "db-1", "parent": None}})
    for _ in range(3):
        assert gitops.held_change("db", "db-5", s, env.rows["db-5"]) is not None
        assert gitops.ticket_worktree("db", env.rows["db-5"], s) is None
    assert len(env.asked) == 1
    assert env.asked[0].answerer == "human"
    assert env.asked[0].question.startswith("db-5 cannot join its change: ")
    assert env.held == ["db-5"]


def test_recorded_member_of_blocked_change_is_held_with_question(env):
    s = state(blocked="why", tickets={"db-5": []})
    env.rows.update({"db-5": row(), "db-1": {"id": "db-1", "parent": None}})
    assert gitops.held_change("db", "db-5", s, env.rows["db-5"]) is not None
    assert gitops.ticket_worktree("db", env.rows["db-5"], s) is None
    assert len(env.asked) == 1
    assert env.held == ["db-5"]


def test_resolution_ticket_of_blocked_change_is_not_held(env):
    s = state(blocked="why", tickets={"db-5": []}, conflict_ticket="db-5")
    env.rows.update({"db-5": row(), "db-1": {"id": "db-1", "parent": None}})
    assert gitops.held_change("db", "db-5", s, env.rows["db-5"]) is None
    assert env.asked == [] and env.held == []


def test_do_merge_with_explicit_target_refuses_held_member(env):
    s = state(blocked="why", tickets={"db-5": []})
    env.rows.update({"db-5": row(), "db-1": {"id": "db-1", "parent": None}})
    ok, why, kind = gitops.do_merge("db", "db-5", s, "feature/x")
    assert (ok, kind) == (False, "change")
    assert why.startswith("db-5 is held: ")
    assert env.merged == []


def test_cyclic_parent_chain_is_held_once(env):
    s = state()
    env.rows.update(
        {
            "db-5": row(parent="db-6"),
            "db-6": row(tid="db-6", parent="db-5"),
        }
    )
    for _ in range(2):
        assert gitops.ticket_worktree("db", env.rows["db-5"], s) is None
    assert len(env.asked) == 1
    assert env.held == ["db-5"]


@pytest.mark.parametrize(
    ("how", "tid", "row_kw"),
    [
        ("recorded", "db-5", {}),
        ("prefix", "db-1.5", {"parent": None}),
    ],
)
def test_open_recorded_or_prefix_member_of_finished_change_is_held(env, how, tid, row_kw):
    s = state(done=True, tickets={tid: []} if how == "recorded" else {})
    env.rows.update({tid: row(tid=tid, **row_kw), "db-1": {"id": "db-1", "parent": None}})
    for _ in range(2):
        assert gitops.ticket_worktree("db", env.rows[tid], s) is None
    ok, _why, kind = gitops.do_merge("db", tid, s)
    assert (ok, kind) == (False, "change")
    assert len(env.asked) == 1 and env.held == [tid] and env.merged == []


@pytest.mark.parametrize("lbls", [[], ["role:work"]])
def test_recorded_member_of_finished_change_without_parent_or_change_label_is_held(env, lbls):
    s = state(done=True, tickets={"db-5": []})
    env.rows["db-5"] = row(parent=None, labels=lbls)
    for _ in range(2):
        assert gitops.held_change("db", "db-5", s, env.rows["db-5"]) is not None
        assert gitops.ticket_worktree("db", env.rows["db-5"], s) is None
    ok, _why, kind = gitops.do_merge("db", "db-5", s)
    assert (ok, kind) == (False, "change")
    assert len(env.asked) == 1 and env.held == ["db-5"] and env.merged == []


@pytest.mark.parametrize("lbls", [[], ["role:work"]])
def test_recorded_member_of_blocked_change_without_parent_or_change_label_is_held(env, lbls):
    s = state(blocked="why", tickets={"db-5": []})
    env.rows["db-5"] = row(parent=None, labels=lbls)
    for _ in range(2):
        assert gitops.held_change("db", "db-5", s, env.rows["db-5"]) is not None
        assert gitops.ticket_worktree("db", env.rows["db-5"], s) is None
    for target in (None, "feature/x"):
        ok, _why, kind = gitops.do_merge("db", "db-5", s, target)
        assert (ok, kind) == (False, "change")
    assert len(env.asked) == 1 and env.held == ["db-5"] and env.merged == []


def test_unresolvable_parent_chain_is_a_detectable_hold_without_change_record(env):
    """A stale row whose parent bd cannot show: held_change returns a hold (not None), so the
    loop and the review-request sync stop it in the same pass; one question only."""
    s = state()
    stale = row(parent="db-missing")
    env.rows["db-5"] = stale
    for _ in range(2):
        held = gitops.held_change("db", "db-5", s, stale)
        assert held is not None and held.blocked
    assert len(env.asked) == 1 and env.held == ["db-5"]


def test_stale_row_with_unresolvable_parent_is_skipped_by_review_request_sync(env, monkeypatch):
    """A ready-to-merge unit whose parent bd cannot show is held in the same pass: no review
    request is started; one question and needs-human follow."""
    from beads_orch.app.loop import merges

    s = state()
    env.rows["db-5"] = row(parent="db-missing", labels=["ready-to-merge"])
    started: list = []
    monkeypatch.setattr(merges, "all_dbs", lambda: ["db"])
    monkeypatch.setattr(merges.adapters_reviewreq, "settings", lambda db: object())
    monkeypatch.setattr(merges.approval, "mode", lambda db: True)
    monkeypatch.setattr(merges, "open_issues", lambda db: [env.rows["db-5"]])
    monkeypatch.setattr(
        merges, "ticket_base", lambda *a: pytest.fail("held unit reached ticket_base")
    )
    monkeypatch.setattr(merges, "_sync_one_review_request", lambda *a: started.append(a) or True)
    for _ in range(2):
        assert merges._sync_review_requests(s) is False
    assert started == []
    assert len(env.asked) == 1 and env.held == ["db-5"]
