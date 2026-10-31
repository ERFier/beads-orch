"""Instance kind, status and step of a Beads row (REQ-431, REQ-432; ADR-0085)."""

from __future__ import annotations

import types

import pytest

from beads_orch import beads, graph
from beads_orch.flowdef import build
from tests.unit.test_flowdef import config

KINDS = {
    "worker": "work",
    "reviewer": "review",
    "replanner": "replan",
    "planner": "plan",
    "archiver": "openspec-archive",
}


def row(tid="app-1", *, status="open", labels=(), **extra) -> dict:
    out = {"id": tid, "title": "t", "status": status, "labels": list(labels)}
    return out | extra


def kind(r, db="app", *, state=None, questions=(), system="sys") -> str:
    return graph.kind_of(
        db, r, role_kinds=KINDS, state=state or {}, questions=questions, system=system
    )


def step(r, k=None, db="app", *, state=None, questions=(), descendants=()) -> str:
    state = state or {}
    k = k or kind(r, db, state=state, questions=questions)
    return graph.step_of(
        db,
        r,
        k,
        role_kinds=KINDS,
        state=state,
        questions=questions,
        descendants=list(descendants),
    )


def test_hold_order_is_the_hold_labels():
    assert set(graph.HOLD_ORDER) == beads.HOLD_LABELS


def test_req431_review_ticket():
    r = row("app-4.2.1", labels=["role:reviewer"])
    assert kind(r) == "review"
    assert graph.instance("app", r, "review", "ticket:review")["role"] == "reviewer"


@pytest.mark.parametrize("wrap", (dict, types.MappingProxyType))
def test_req431_mapping_state_like_dict(wrap):
    reviews = wrap({"app:app-1": "app-0"})
    wps = wrap({"sys-1": wrap({"db": "app", "epic": "app-2"})})
    pipeline_run = wrap(
        {"steps": ["start", "propose", "approve-proposal"], "index": 1, "change_ticket": "app-4"}
    )
    pipeline = wrap({"app": pipeline_run})
    spec = wrap({"change_ticket": "app-4", "integration": True})
    specs = wrap({"app:openspec/changes/x": spec})

    review_state = wrap({"reviews": reviews})
    wp_state = wrap({"wps": wps})
    pipeline_state = wrap({"pipeline": pipeline})
    spec_state = wrap({"specs": specs})

    assert kind(row("app-1"), state=review_state) == "review"
    assert kind(row("sys-1"), "sys", state=wp_state) == "work-package"
    change = row("app-4", **EPIC)
    assert step(change, "change", state=pipeline_state) == "change:propose"
    assert step(change, "change", state=spec_state) == "change:change-merge"


def test_req431_change_ticket():
    assert kind(row("app-4", issue_type="epic", labels=["change:export"])) == "change"


def test_req431_hold_label_status():
    assert graph.status_of(row(labels=["needs-human"])) == "needs-human"
    assert graph.status_of(row(labels=["awaiting-repo", "awaiting-review"])) == "awaiting-review"
    assert graph.status_of(row(status="in_progress\nx")) == "in_progress"


def test_req431_same_id_two_repos():
    ids = [graph.instance(db, row("x-1"), "ticket", "ticket:start")["id"] for db in "ab"]
    assert ids == ["a:x-1", "b:x-1"]


def test_instance_keys():
    r = row("app-1", title="a\nb")
    assert graph.instance("app", r, "ticket", "ticket:start") == {
        "id": "app:app-1",
        "kind": "ticket",
        "repo": "app",
        "title": "a",
        "status": "open",
        "step": "ticket:start",
        "role": None,
    }


EPIC = {"issue_type": "epic", "labels": ["change:x"]}
QUESTION = {"id": "app-9", "db": "app", "blocks": "app-1", "answerer": "opus", "answer": None}


@pytest.mark.parametrize(
    ("r", "db", "state", "questions", "expected"),
    [
        (row("app-9"), "app", {}, [QUESTION], "question"),
        (row("app-9"), "app", {"reviews": {"app:app-9": "app-1"}}, [QUESTION], "question"),
        (
            row("app-9"),
            "app",
            {},
            [QUESTION | {"id": "z", "mirror": {"db": "app", "id": "app-9"}}],
            "question",
        ),
        (row("app-9"), "other", {}, [QUESTION], "ticket"),
        (
            row("sys-3"),
            "sys",
            {"wps": {"sys-3": {"db": "app", "epic": "app-2"}}},
            [],
            "work-package",
        ),
        (row("sys-3"), "app", {"wps": {"sys-3": {}}}, [], "ticket"),
        (row("sys-3", **EPIC), "sys", {"wps": {"sys-3": {}}}, [], "work-package"),
        (row("app-4", **EPIC), "app", {"reviews": {"app:app-4": "app-1"}}, [], "change"),
        (row("app-4", **EPIC, parent="app-1"), "app", {}, [], "ticket"),
        (row("app-4", **EPIC, parent=False), "app", {}, [], "ticket"),
        (row("app-4", **EPIC, parent=0), "app", {}, [], "ticket"),
        (row("app-4", **EPIC, parent=[]), "app", {}, [], "ticket"),
        (row("app-4", **EPIC, parent={}), "app", {}, [], "ticket"),
        (row("app-4.1", **EPIC), "app", {}, [], "ticket"),
        (row("app-4", issue_type="epic"), "app", {}, [], "ticket"),
        (row("app-4", issue_type="task", labels=["change:x"]), "app", {}, [], "ticket"),
        (row("app-5"), "app", {"reviews": {"app:app-5": "app-1"}}, [], "review"),
        (row("app-5"), "app", {"reviews": "bad", "wps": []}, [], "ticket"),
        (row("app-3.1"), "app", {}, [], "ticket"),
        (row("app-3"), "app", {}, [], "ticket"),
    ],
)
def test_req431_kind_order(r, db, state, questions, expected):
    assert kind(r, db, state=state, questions=questions) == expected


def test_review_of_names_parent(monkeypatch):
    monkeypatch.setattr(graph.shared, "review_of", lambda _r: "app-3")
    assert kind(row("app-3.1")) == "review"


def test_req432_merged_ticket():
    r = row(status="closed", close_reason="Merged into develop")
    assert step(r) == "ticket:merged"


def test_req432_waiting_for_review():
    assert step(row("app-2", status="closed", labels=["awaiting-review"])) == "ticket:review"


def test_req432_running():
    assert step(row("app-3", status="in_progress", labels=["role:worker"])) == "ticket:implement"


def test_req432_waiting_for_dispatch():
    assert step(row("app-5", labels=["role:worker"])) == "ticket:start"


def test_req432_question_for_human():
    q = {"id": "app-20", "db": "app", "blocks": "app-3", "answerer": "human", "answer": None}
    assert step(row("app-20"), questions=[q]) == "ticket:needs-human"


def pipeline(step_name, change="sys-1", index=1, db="sys"):
    run = {"steps": ["start", "propose", "approve-proposal"], "index": index}
    return {"pipeline": {db: run | {"change_ticket": change}}} if step_name else {}


def test_req432_change_with_open_tickets():
    r = row("app-4", **EPIC)
    kids = [row("app-4.1", labels=["role:worker"]), row("app-4.2", status="closed")]
    assert step(r, descendants=kids, state=pipeline("propose")) == "change:tickets"


CLOSED = {"status": "closed"}


TICKET_CASES = [
    (
        row(**CLOSED, close_reason="Merged into develop", labels=["needs-human"]),
        "ticket:merged",
    ),
    (row(**CLOSED, close_reason="Change merged into develop"), "ticket:merged"),
    (row(**CLOSED, close_reason="Merged"), "ticket:closed"),
    (row(**CLOSED, close_reason=7), "ticket:closed"),
    (row(status="open", close_reason="Merged into x"), "ticket:start"),
    (row(**CLOSED, labels=["needs-human", "awaiting-review"]), "ticket:needs-human"),
    (row(labels=["awaiting-review"]), "ticket:review"),
    (row(labels=["ready-to-merge", "awaiting-repo"]), "ticket:approval"),
    (row(labels=["awaiting-repo"]), "ticket:implement"),
    (row(**CLOSED), "ticket:closed"),
    (row(**CLOSED, labels=["role:reviewer"]), "ticket:closed"),
    (row(labels=["role:reviewer"]), "ticket:review"),
    (row(labels=["role:replanner"]), "ticket:replan"),
    (row(labels=["role:planner"]), "change:plan"),
    (row(labels=["role:archiver"]), "change:archive"),
    (row(status="in_progress", labels=["role:archiver"]), "change:archive"),
    (row(status="in_progress"), "ticket:implement"),
    (row(status="blocked", labels=["role:worker"]), "ticket:start"),
    (row(status="deferred"), "ticket:start"),
    (row(labels=["role:unknown"]), "ticket:start"),
]


@pytest.mark.parametrize(("r", "expected"), TICKET_CASES)
def test_req432_ticket_step_table(r, expected):
    assert step(r, "ticket") == expected
    assert step(r, "review") == expected
    assert step(r, "work-package") == expected


QUESTION_CASES = [
    (row("app-9"), [QUESTION | {"answer": "go"}], "ticket:closed"),
    (row("app-9"), [QUESTION | {"answer": "go", "answerer": "human"}], "ticket:closed"),
    (row("app-9", **CLOSED), [QUESTION | {"answerer": "human"}], "ticket:closed"),
    (row("app-9"), [QUESTION], "ticket:implement"),
    (row("app-9"), [QUESTION | {"answerer": 3}], "ticket:implement"),
    *(
        (row("app-9"), [QUESTION | {"answerer": "human", "answer": bad}], "ticket:needs-human")
        for bad in (True, 7, ["go"], {"option": "A"}, "")
    ),
]


@pytest.mark.parametrize(("r", "questions", "expected"), QUESTION_CASES)
def test_req432_question_step_table(r, questions, expected):
    assert step(r, "question", questions=questions) == expected


def _child(role=None, **extra):
    return row("app-4.1", labels=[f"role:{role}"] if role else [], **extra)


SPEC = {"specs": {"app:openspec/changes/x": {"change_ticket": "app-4", "integration": True}}}


CHANGE_CASES = [
    (row("app-4", **EPIC, **CLOSED), pipeline("propose", "app-4"), [], "change:done"),
    pytest.param(
        row("app-4", **EPIC),
        pipeline("propose", "app-4", 1, "app"),
        [],
        "change:propose",
        id="req432_change_being_proposed",
    ),
    (
        row("app-4", **EPIC),
        pipeline("propose", "app-4", 2, "app"),
        [],
        "change:approve-proposal",
    ),
    (row("app-4", **EPIC), pipeline("propose", "app-4", 0, "app"), [], "change:tickets"),
    (row("app-4", **EPIC), pipeline("propose", "app-4", 5, "app"), [], "change:tickets"),
    (row("app-4", **EPIC), pipeline("propose", "app-5", 1, "app"), [], "change:tickets"),
    (
        row("app-4", **EPIC),
        {"pipeline": {"app": {"steps": "propose", "index": 0, "change_ticket": "app-4"}}},
        [],
        "change:tickets",
    ),
    (row("app-4", **EPIC), {}, [_child("planner")], "change:plan"),
    (row("app-4", **EPIC), {}, [_child("replanner")], "change:replan"),
    (row("app-4", **EPIC), {}, [_child("archiver")], "change:archive"),
    (row("app-4", **EPIC), {}, [_child("archiver"), _child("replanner")], "change:replan"),
    (row("app-4", **EPIC), {}, [_child("archiver"), _child("planner")], "change:plan"),
    (row("app-4", **EPIC), {}, [_child("planner", **CLOSED)], "change:tickets"),
    (row("app-4", **EPIC), SPEC, [], "change:change-merge"),
    (row("app-4", **EPIC), SPEC, [_child("worker")], "change:tickets"),
    (row("app-4", **EPIC), SPEC, [_child("worker", **CLOSED)], "change:change-merge"),
    (
        row("app-4", **EPIC),
        {"specs": {"app:x": {"change_ticket": "app-4", "integration": "yes"}}},
        [],
        "change:tickets",
    ),
    (row("app-4", **EPIC), {}, [], "change:tickets"),
]


@pytest.mark.parametrize(("r", "state", "descendants", "expected"), CHANGE_CASES)
def test_req432_change_step_table(r, state, descendants, expected):
    assert step(r, "change", state=state, descendants=descendants) == expected


def test_req432_every_step_names_a_node(tmp_path):
    cfg = config(tmp_path)
    nodes = {f"{lv['level']}:{n['id']}" for lv in build(cfg, "sys")["levels"] for n in lv["nodes"]}
    returned = {step(r, k) for r, _ in TICKET_CASES for k in ("ticket", "review", "work-package")}
    returned |= {step(r, "question", questions=q) for r, q, _ in QUESTION_CASES}
    returned |= {
        step(r, "change", state=s, descendants=d)
        for r, s, d, _ in (
            case.values if isinstance(case, pytest.ParameterSet) else case for case in CHANGE_CASES
        )
    }
    assert returned <= nodes
