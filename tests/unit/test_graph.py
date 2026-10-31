"""Pure classification and step selection for orch-flow instances (REQ-431, REQ-432)."""

from __future__ import annotations

import pytest

from beads_orch import beads
from beads_orch.config import Config
from beads_orch.flowdef import build
from beads_orch.graph import HOLD_ORDER, instance, instance_id, kind_of, status_of, step_of

ROLE_KINDS = {
    "reviewer": "review",
    "planner": "plan",
    "replanner": "replan",
    "archiver": "openspec-archive",
    "worker": "work",
}


def row(tid="app-1", **kwargs):
    return {"id": tid, "title": "Example", "status": "open", "labels": [], **kwargs}


def classify(r, *, state=None, questions=(), db="app", system="sys"):
    return kind_of(
        db, r, role_kinds=ROLE_KINDS, state=state or {}, questions=questions, system=system
    )


def step(r, kind="ticket", *, state=None, questions=(), descendants=None, db="app"):
    return step_of(
        db,
        r,
        kind,
        role_kinds=ROLE_KINDS,
        state=state or {},
        questions=questions,
        descendants=descendants or [],
    )


def test_req431_review_ticket():
    r = row("app-4.2.1", labels=["role:reviewer"])
    assert classify(r) == "review"
    assert instance("app", r, "review", "ticket:review")["role"] == "reviewer"


def test_req431_change_ticket():
    assert classify(row("app-4", issue_type="epic", labels=["change:export"])) == "change"


def test_req431_hold_label_status():
    assert status_of(row(labels=["needs-human"])) == "needs-human"


def test_req431_same_id_two_repos():
    assert instance_id("a", "x-1") == "a:x-1"
    assert instance_id("b", "x-1") == "b:x-1"


def test_hold_order_matches_beads():
    assert set(HOLD_ORDER) == beads.HOLD_LABELS


@pytest.mark.parametrize(
    ("r", "expected"),
    [
        pytest.param(
            row(status="closed", close_reason="Merged into develop"),
            "ticket:merged",
            id="req432_merged_ticket",
        ),
        pytest.param(
            row(status="closed", close_reason="Change merged into develop"),
            "ticket:merged",
            id="change-merged-prefix",
        ),
        pytest.param(
            row(status="closed", close_reason="Merged"), "ticket:closed", id="merged-without-space"
        ),
        (row(labels=["needs-human"]), "ticket:needs-human"),
        pytest.param(
            row(status="closed", labels=["awaiting-review"]),
            "ticket:review",
            id="req432_waiting_for_review",
        ),
        (row(status="closed", labels=["ready-to-merge"]), "ticket:approval"),
        (row(labels=["awaiting-repo"]), "ticket:implement"),
        (row(status="closed"), "ticket:closed"),
        (row(labels=["role:reviewer"]), "ticket:review"),
        (row(labels=["role:replanner"]), "ticket:replan"),
        (row(labels=["role:planner"]), "change:plan"),
        (row(labels=["role:archiver"]), "change:archive"),
        pytest.param(row(status="in_progress"), "ticket:implement", id="req432_running"),
        pytest.param(row(status="blocked"), "ticket:start", id="req432_waiting_for_dispatch"),
    ],
)
def test_ticket_step_table(r, expected):
    assert step(r) == expected


@pytest.mark.parametrize(
    ("q", "r", "expected"),
    [
        ({"id": "app-1", "db": "app", "answer": "yes"}, row(), "ticket:closed"),
        pytest.param(
            {"id": "app-1", "db": "app", "answerer": "human"},
            row(),
            "ticket:needs-human",
            id="req432_question_for_human",
        ),
        (
            {"id": "app-1", "db": "app", "answerer": "agent", "answer": "done"},
            row(),
            "ticket:closed",
        ),
        ({"id": "app-1", "db": "app", "answerer": "agent"}, row(), "ticket:implement"),
        ({"id": "app-1", "db": "app"}, row(status="closed"), "ticket:closed"),
    ],
)
def test_question_step_table(q, r, expected):
    assert step(r, "question", questions=[q]) == expected


@pytest.mark.parametrize(
    ("state", "descendants", "closed", "expected"),
    [
        ({}, [], True, "change:done"),
        pytest.param(
            {"pipeline": {"app": {"change_ticket": "app-4", "steps": ["02-propose"], "index": 0}}},
            [],
            False,
            "change:propose",
            id="req432_change_being_proposed",
        ),
        (
            {
                "pipeline": {
                    "app": {"change_ticket": "app-4", "steps": ["approve-proposal"], "index": 0}
                }
            },
            [],
            False,
            "change:approve-proposal",
        ),
        ({}, [row("app-4.1", labels=["role:planner"])], False, "change:plan"),
        ({}, [row("app-4.1", labels=["role:replanner"])], False, "change:replan"),
        ({}, [row("app-4.1", labels=["role:archiver"])], False, "change:archive"),
        (
            {"specs": {"app:openspec/changes/x": {"change_ticket": "app-4", "integration": True}}},
            [],
            False,
            "change:change-merge",
        ),
        pytest.param(
            {},
            [row("app-4.1", labels=["role:worker"])],
            False,
            "change:tickets",
            id="req432_change_with_open_tickets",
        ),
    ],
)
def test_change_step_table(state, descendants, closed, expected):
    assert (
        step(
            row("app-4", status="closed" if closed else "open"),
            "change",
            state=state,
            descendants=descendants,
        )
        == expected
    )


def test_req431_question_and_review_kind_precedence():
    state = {"reviews": {"app:app-1": "app-0"}}
    q = [{"id": "other", "db": "app", "mirror": {"db": "app", "id": "app-1"}}]
    assert classify(row(), state=state, questions=q) == "question"


def test_every_step_is_a_flow_node(tmp_path):
    path = tmp_path / "orch.toml"
    path.write_text(
        "[workspace]\nsystem_repo='sys'\n[repos.sys]\npath='sys'\nbase_branch='develop'\n"
        "[roles.propose]\nkind='work'\nlevel='repo'\ntool='t'\n",
        encoding="utf-8",
    )
    cfg = Config().load(path)
    doc = build(cfg, "sys")
    nodes = {f"{level['level']}:{node['id']}" for level in doc["levels"] for node in level["nodes"]}
    outputs = [
        step(row("app-1", status="closed", close_reason="Merged into develop")),
        step(row("app-2", labels=["needs-human"])),
        step(row("app-3", labels=["awaiting-review"])),
        step(row("app-4", labels=["ready-to-merge"])),
        step(row("app-5", labels=["awaiting-repo"])),
        step(row("app-6", status="closed")),
        step(row("app-7", labels=["role:reviewer"])),
        step(row("app-8", labels=["role:replanner"])),
        step(row("app-9", labels=["role:planner"])),
        step(row("app-10", labels=["role:archiver"])),
        step(row("app-11", status="in_progress")),
        step(row("app-12")),
        step(row("app-13"), "question"),
        step(
            row("app-16"),
            "question",
            questions=[{"id": "app-16", "db": "app", "answerer": "agent", "answer": "done"}],
        ),
        step(row("app-14", status="closed"), "change"),
        step(row("app-15"), "change"),
        step(row("app-17", status="closed", close_reason="Change merged into develop")),
        step(
            row("app-18"),
            "change",
            state={
                "pipeline": {"app": {"change_ticket": "app-18", "steps": ["propose"], "index": 0}}
            },
        ),
        step(
            row("app-19"),
            "change",
            state={
                "pipeline": {
                    "app": {"change_ticket": "app-19", "steps": ["approve-proposal"], "index": 0}
                }
            },
        ),
        step(
            row("app-20", issue_type="epic", labels=["change:sample"]),
            "change",
            descendants=[row("app-20.1", labels=["role:planner"])],
        ),
        step(row("app-21"), "change", descendants=[row("app-21.1", labels=["role:replanner"])]),
        step(row("app-22"), "change", descendants=[row("app-22.1", labels=["role:archiver"])]),
        step(
            row("app-23"),
            "change",
            state={"specs": {"app:x": {"change_ticket": "app-23", "integration": True}}},
        ),
    ]
    assert set(outputs) <= nodes
