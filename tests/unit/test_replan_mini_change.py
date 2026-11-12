"""A replan into several sub-tickets opens a mini change record (ADR-0105, REQ-521)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beads_orch.app import gitops
from beads_orch.platform.config import C
from beads_orch.platform.util import change_name_of, replan_of

KEY = "db:replan/x-7"
PARENT = {"id": "x-7", "title": "Parent", "issue_type": "bug", "labels": []}


def row(tid: str, role: str = "impl") -> dict:
    return {"id": tid, "status": "open", "labels": [f"role:{role}"]}


class Env:
    def __init__(self) -> None:
        self.rows: list[dict] = []
        self.calls: list[str] = []
        self.logs: list[str] = []


@pytest.fixture
def env(monkeypatch):
    e = Env()
    monkeypatch.setattr(
        C, "repos", {"db": {"base_branch": "develop", "integration_branches": True}}, raising=False
    )
    monkeypatch.setattr(C, "general", {"branch_prefixes": {"bug": "fix"}}, raising=False)
    monkeypatch.setattr(
        C,
        "roles",
        {"impl": {"kind": "work"}, "replan": {"kind": "replan"}, "review": {"kind": "review"}},
        raising=False,
    )

    def open_issues(db):
        e.calls.append(f"bd list {db}")
        return e.rows

    def no_show(*a, **k):
        raise AssertionError("bd show is not allowed")

    monkeypatch.setattr(gitops, "open_issues", open_issues)
    monkeypatch.setattr(gitops, "issue", no_show)
    monkeypatch.setattr("beads_orch.app.gitops.log", e.logs.append)
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", e.logs.append)
    monkeypatch.setattr("beads_orch.app.gitops.log", e.logs.append)
    return e


def state(**extra) -> dict:
    return {"specs": {}, "tickets": {}, **extra}


def test_req521_two_sub_tickets_open_the_record(env):
    env.rows = [row("x-7.1"), row("x-7.2")]
    s = state()
    assert gitops.open_replan_change("db", PARENT, s) == KEY
    rec = s["specs"][KEY]
    assert rec["format"] == "replan" and rec["epic"] == "x-7" and rec["integration"] is True
    assert rec["tickets"] == {"x-7.1": [], "x-7.2": []}
    assert env.logs == ["x-7: sub-tickets build on fix/replan-x-7 (mini change)"]


def test_req521_one_sub_ticket(env):
    env.rows = [row("x-7.1")]
    s = state()
    assert gitops.open_replan_change("db", PARENT, s) is None
    assert s["specs"] == {}
    assert env.logs == ["x-7: sub-tickets merge into develop one by one: one sub-ticket"]


def test_req521_no_sub_ticket_logs_nothing(env):
    assert gitops.open_replan_change("db", PARENT, state()) is None
    assert env.logs == []


def test_req521_no_integration_branches(env, monkeypatch):
    monkeypatch.setattr(C, "repos", {"db": {"base_branch": "develop"}}, raising=False)
    env.rows = [row("x-7.1"), row("x-7.2")]
    s = state()
    assert gitops.open_replan_change("db", PARENT, s) is None
    assert s["specs"] == {}
    assert env.logs == ["x-7: sub-tickets merge into develop one by one: no integration branches"]


def test_req521_started_sub_ticket(env):
    env.rows = [row("x-7.2"), row("x-7.1")]
    s = state(tickets={"db:x-7.1": {"branch": "fix/x-7.1-a"}})
    assert gitops.open_replan_change("db", PARENT, s) is None
    assert s["specs"] == {}
    assert env.logs == ["x-7: sub-tickets merge into develop one by one: x-7.1 already started"]


def test_req521_earlier_unstarted_sub_ticket_counts(env):
    env.rows = [row("x-7.1"), row("x-7.2")]
    s = state(tickets={"db:x-7.1": {"branch": None}})
    assert gitops.open_replan_change("db", PARENT, s) == KEY
    assert list(s["specs"][KEY]["tickets"]) == ["x-7.1", "x-7.2"]


def test_req521_review_child_does_not_count(env):
    env.rows = [row("x-7.1", "review"), row("x-7.2")]
    s = state()
    assert gitops.open_replan_change("db", PARENT, s) is None
    assert s["specs"] == {}
    assert env.logs == ["x-7: sub-tickets merge into develop one by one: one sub-ticket"]


def test_req521_ticket_of_a_change_gets_no_record_and_no_log(env):
    env.rows = [row("x-7.1"), row("x-7.2")]
    s = state(
        specs={
            "db:openspec/changes/y": {"integration": True, "epic": "y-1", "tickets": {"x-7": []}}
        }
    )
    assert gitops.open_replan_change("db", PARENT, s) is None
    assert list(s["specs"]) == ["db:openspec/changes/y"]
    assert env.logs == []


def test_req521_replanned_again_extends_the_same_record(env):
    env.rows = [row("x-7.1"), row("x-7.2")]
    s = state()
    assert gitops.open_replan_change("db", PARENT, s) == KEY
    env.rows += [row("x-7.3", "replan"), row("x-7.4")]
    assert gitops.open_replan_change("db", PARENT, s) == KEY
    assert list(s["specs"]) == [KEY]
    assert list(s["specs"][KEY]["tickets"]) == ["x-7.1", "x-7.2", "x-7.3", "x-7.4"]
    assert gitops.open_replan_change("db", PARENT, s) == KEY  # a replay changes nothing
    assert len(s["specs"][KEY]["tickets"]) == 4


def test_req521_one_bd_list_and_no_bd_show(env):
    env.rows = [row("x-7.1"), row("x-7.2"), row("x-7.3")]
    gitops.open_replan_change("db", PARENT, state())
    assert env.calls == ["bd list db"]


def test_req521_unreadable_list_writes_nothing(env, monkeypatch):
    def broken(db):
        raise RuntimeError("bd list failed")

    monkeypatch.setattr(gitops, "open_issues", broken)
    s = state()
    assert gitops.open_replan_change("db", PARENT, s) is None
    assert s["specs"] == {}


@pytest.mark.parametrize(
    ("key", "replanned", "name"),
    [
        ("db:replan/x-7", "x-7", "replan-x-7"),
        ("db:replan/", None, ""),
        ("db:replan/a/b", None, "b"),
        ("db:bug-batch/n", None, "bugs-n"),
        ("db:openspec/changes/y", None, "y"),
    ],
)
def test_req521_replan_key_names(key, replanned, name):
    assert replan_of(key) == replanned
    assert change_name_of(key) == name


def test_replanned_scope_lists_closed_sub_tickets(monkeypatch):
    """The integrating run and its review see the sub-tickets' goals (ADR-0105)."""
    from beads_orch.app import agents

    monkeypatch.setattr(
        C,
        "roles",
        {"impl": {"kind": "work"}, "review": {"kind": "review"}},
        raising=False,
    )
    rows = [
        {
            "id": "x-7.1",
            "title": "Narrow it",
            "status": "closed",
            "labels": ["role:impl"],
            "description": "Goal: never removes human-task.\nFiles: a.py",
        },
        {"id": "x-7.2", "title": "Open", "status": "open", "labels": ["role:impl"]},
        {"id": "x-7.1.1", "title": "Deeper", "status": "closed", "labels": ["role:impl"]},
        {"id": "x-7.r", "title": "Review", "status": "closed", "labels": ["role:review"]},
    ]
    monkeypatch.setattr(agents, "all_issues", lambda db: rows)
    monkeypatch.setattr(
        agents, "question_repo", lambda: SimpleNamespace(questions=lambda *a: iter(()))
    )
    monkeypatch.setattr(agents, "decisions_text", lambda db, i=None: "")
    monkeypatch.setattr(agents, "memories_text", lambda db: "")
    ticket = {"id": "x-7", "title": "Parent", "description": "removes human-task"}

    text = agents.ticket_context("db", ticket, {}, replanned=True)
    assert "## Replanned scope" in text
    assert "- x-7.1: Narrow it | Goal: never removes human-task." in text
    for absent in ("x-7.2", "x-7.1.1", "x-7.r"):
        assert absent not in text.split("## Replanned scope")[1]
    assert "## Replanned scope" not in agents.ticket_context("db", ticket, {})


def test_req574_replan_over_the_limit(env, monkeypatch):
    monkeypatch.setattr(C, "pipelines", {"db": {"max_changes": 3}}, raising=False)
    env.rows = [row("x-7.1"), row("x-7.2")]
    s = state(
        specs={
            "db:bug-batch/a": {"format": "bugs", "epic": "x-1", "tickets": {}},
            "db:bug-batch/b": {"format": "bugs", "epic": "x-2", "tickets": {}},
            "db:replan/x-3": {"format": "replan", "epic": "x-3", "tickets": {}},
        }
    )
    assert gitops.open_replan_change("db", PARENT, s) == KEY
    assert env.logs == [
        "x-7: sub-tickets build on fix/replan-x-7 (mini change, change slot 4 of 3)"
    ]


@pytest.mark.parametrize(
    "created, subs, epic_row, keys",
    [
        (["e-1", "e-1.1", "e-1.2"], ["e-1.1", "e-1.2"], True, ["db:replan/e-1"]),
        (["e-1", "e-1.1"], ["e-1.1"], True, []),  # a single-ticket plan merges directly
        (["e-1.1", "e-1.2"], [], False, []),  # no epic created
        (["p-1.1", "p-1.2"], ["p-1.1", "p-1.2"], False, ["db:replan/p-1"]),  # the plan is the head
    ],
)
def test_req521_plan_opens_mini_change_for_two_tickets(
    env, monkeypatch, created, subs, epic_row, keys
):
    from beads_orch.app.kinds import plan as kinds_plan

    epic = {"id": "e-1", "title": "Measures", "issue_type": "epic", "labels": []}
    env.rows = [row(t) for t in subs]
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.open_issues", lambda db: [epic] if epic_row else []
    )
    s = state()
    plan = {"id": "p-1", "title": "Plan", "issue_type": "task", "labels": []}
    w = SimpleNamespace(call=lambda f, *a: f(*a))
    kinds_plan._open_plan_changes("db", plan, s, created, w)
    assert list(s["specs"]) == keys


def test_req521_threat_epic_of_a_plan_carries_the_mini_change(env, monkeypatch):
    from beads_orch.app.kinds import plan as kinds_plan

    epic = {
        "id": "e-1",
        "issue_type": "epic",
        "labels": [],
        "description": "x\n\norch-key: threat-epic:db:r-1:spoof",
    }
    env.rows = [row("e-1.3"), row("e-1.4")]
    monkeypatch.setattr("beads_orch.app.kinds.plan.open_issues", lambda db: [epic])
    s = state()
    plan = {"id": "e-1.2", "title": "Plan", "issue_type": "task", "labels": []}
    w = SimpleNamespace(call=lambda f, *a: f(*a))
    kinds_plan._open_plan_changes("db", plan, s, ["e-1.3", "e-1.4"], w)
    assert list(s["specs"]) == ["db:replan/e-1"]
    assert s["specs"]["db:replan/e-1"]["tickets"] == {"e-1.3": [], "e-1.4": []}
