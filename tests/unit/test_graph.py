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
        (row(status="closed", close_reason="Merged into develop"), "ticket:merged"),
        (row(status="closed", close_reason="Change merged into develop"), "ticket:merged"),
        (row(status="closed", close_reason="Merged"), "ticket:closed"),
        (row(labels=["needs-human"]), "ticket:needs-human"),
        (row(status="closed", labels=["awaiting-review"]), "ticket:review"),
        (row(status="closed", labels=["ready-to-merge"]), "ticket:approval"),
        (row(labels=["awaiting-repo"]), "ticket:implement"),
        (row(status="closed"), "ticket:closed"),
        (row(labels=["role:reviewer"]), "ticket:review"),
        (row(labels=["role:replanner"]), "ticket:replan"),
        (row(labels=["role:planner"]), "change:plan"),
        (row(labels=["role:archiver"]), "change:archive"),
        (row(status="in_progress"), "ticket:implement"),
        (row(status="blocked"), "ticket:start"),
    ],
)
def test_ticket_step_table(r, expected):
    assert step(r) == expected


@pytest.mark.parametrize(
    ("q", "r", "expected"),
    [
        ({"id": "app-1", "db": "app", "answer": "yes"}, row(), "ticket:closed"),
        ({"id": "app-1", "db": "app", "answerer": "human"}, row(), "ticket:needs-human"),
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
        (
            {"pipeline": {"app": {"change_ticket": "app-4", "steps": ["02-propose"], "index": 0}}},
            [],
            False,
            "change:propose",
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
        ({}, [], False, "change:tickets"),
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


@pytest.mark.parametrize(
    ("kind", "row_id", "state", "questions", "expected"),
    [
        ("ticket", "app-1", {}, [], "ticket:merged"),
        ("ticket", "app-2", {}, [], "ticket:review"),
        ("ticket", "app-3", {}, [], "ticket:implement"),
        ("ticket", "app-5", {}, [], "ticket:start"),
        (
            "question",
            "app-20",
            {},
            [{"id": "app-20", "db": "app", "answerer": "human"}],
            "ticket:needs-human",
        ),
        (
            "change",
            "sys-1",
            {"pipeline": {"sys": {"change_ticket": "sys-1", "steps": ["propose"], "index": 0}}},
            [],
            "change:propose",
        ),
        ("change", "app-4", {}, [], "change:tickets"),
    ],
)
def test_req432_scenarios(kind, row_id, state, questions, expected):
    labels = {"app-2": ["awaiting-review"]}.get(row_id, [])
    status = {"app-1": "closed", "app-2": "closed", "app-3": "in_progress"}.get(row_id, "open")
    close_reason = "Merged into develop" if row_id == "app-1" else None
    r = row(row_id, status=status, labels=labels)
    if close_reason is not None:
        r["close_reason"] = close_reason
    if row_id in ("app-3", "app-5"):
        r["labels"].append("role:worker")
    if row_id == "app-4":
        r["issue_type"] = "epic"
    descendants = [row("app-4.1", labels=["role:worker"])] if row_id == "app-4" else []
    assert (
        step(
            r,
            kind,
            state=state,
            questions=questions,
            descendants=descendants,
            db="sys" if row_id == "sys-1" else "app",
        )
        == expected
    )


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
        step(row("app-14", status="closed"), "change"),
        step(row("app-15"), "change"),
    ]
    assert set(outputs) <= nodes
