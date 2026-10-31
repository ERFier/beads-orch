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


def classify(r, *, state=None, questions=(), db="app"):
    return kind_of(
        db, r, role_kinds=ROLE_KINDS, state=state or {}, questions=questions, system="sys"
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


def pipeline(ticket, step_name):
    return {"pipeline": {"app": {"change_ticket": ticket, "steps": [step_name], "index": 0}}}


def spec(integration):
    return {
        "specs": {"app:openspec/changes/x": {"change_ticket": "app-4", "integration": integration}}
    }


Q_HUMAN = {"id": "app-1", "db": "app", "answerer": "human"}

# Decision 4, ticket/review/work-package table: (id, row, expected step).
TICKET_CASES = [
    (
        "req432_merged_ticket",
        row(status="closed", close_reason="Merged into develop"),
        "ticket:merged",
    ),
    (
        "change-merged-prefix",
        row(status="closed", close_reason="Change merged into develop"),
        "ticket:merged",
    ),
    (
        "merged-beats-hold",
        row(status="closed", close_reason="Merged into x", labels=["needs-human"]),
        "ticket:merged",
    ),
    ("merged-without-space", row(status="closed", close_reason="Merged"), "ticket:closed"),
    ("merged-not-closed", row(close_reason="Merged into develop"), "ticket:start"),
    (
        "close-reason-wrong-type",
        row(status="closed", close_reason=["Merged into x"]),
        "ticket:closed",
    ),
    ("needs-human", row(labels=["needs-human"]), "ticket:needs-human"),
    ("req432_waiting_for_review", row(labels=["awaiting-review", "role:worker"]), "ticket:review"),
    (
        "review-label-beats-closed",
        row(status="closed", labels=["awaiting-review"]),
        "ticket:review",
    ),
    ("approval", row(labels=["ready-to-merge"]), "ticket:approval"),
    ("awaiting-repo", row(labels=["awaiting-repo"]), "ticket:implement"),
    ("hold-beats-role", row(labels=["needs-human", "role:planner"]), "ticket:needs-human"),
    ("closed", row(status="closed"), "ticket:closed"),
    ("closed-beats-role", row(status="closed", labels=["role:reviewer"]), "ticket:closed"),
    ("role-review", row(labels=["role:reviewer"]), "ticket:review"),
    ("role-replan", row(labels=["role:replanner"]), "ticket:replan"),
    ("role-plan", row(labels=["role:planner"]), "change:plan"),
    ("role-archive", row(labels=["role:archiver"]), "change:archive"),
    ("role-beats-in-progress", row(status="in_progress", labels=["role:planner"]), "change:plan"),
    ("req432_running", row(status="in_progress", labels=["role:worker"]), "ticket:implement"),
    ("req432_waiting_for_dispatch", row(labels=["role:worker"]), "ticket:start"),
    ("blocked", row(status="blocked"), "ticket:start"),
    ("malformed-labels", row(status="in_progress", labels=[7, None, "x"]), "ticket:implement"),
    ("labels-not-a-list", row(labels="needs-human"), "ticket:start"),
]

# Decision 4, question table: (id, row, questions, expected step).
QUESTION_CASES = [
    (
        "agent-answered",
        row(),
        [{**Q_HUMAN, "answerer": "agent", "answer": "done"}],
        "ticket:closed",
    ),
    ("human-answered", row(), [{**Q_HUMAN, "answer": "yes"}], "ticket:closed"),
    ("closed", row(status="closed"), [{"id": "app-1", "db": "app"}], "ticket:closed"),
    ("req432_question_for_human", row(), [Q_HUMAN], "ticket:needs-human"),
    ("agent-open", row(), [{**Q_HUMAN, "answerer": "agent"}], "ticket:implement"),
    ("no-answerer", row(), [{"id": "app-1", "db": "app"}], "ticket:implement"),
    (
        "mirror-id",
        row(),
        [{"id": "q", "db": "sys", "answerer": "human", "mirror": {"db": "app", "id": "app-1"}}],
        "ticket:needs-human",
    ),
    ("empty-answer", row(), [{**Q_HUMAN, "answer": ""}], "ticket:needs-human"),
    ("answer-true", row(), [{**Q_HUMAN, "answer": True}], "ticket:needs-human"),
    ("answer-number", row(), [{**Q_HUMAN, "answer": 7}], "ticket:needs-human"),
    ("answer-list", row(), [{**Q_HUMAN, "answer": ["x"]}], "ticket:needs-human"),
    ("answer-object", row(), [{**Q_HUMAN, "answer": {"x": 1}}], "ticket:needs-human"),
    ("answerer-wrong-type", row(), [{**Q_HUMAN, "answerer": ["human"]}], "ticket:implement"),
]

# Decision 4, change table: (id, row, state, descendants, expected step).
CHANGE_CASES = [
    ("done", row("app-4", status="closed"), pipeline("app-4", "propose"), [], "change:done"),
    (
        "req432_change_being_proposed",
        row("app-4"),
        pipeline("app-4", "propose"),
        [],
        "change:propose",
    ),
    (
        "approve-proposal",
        row("app-4"),
        pipeline("app-4", "approve-proposal"),
        [],
        "change:approve-proposal",
    ),
    ("pipeline-other-change", row("app-4"), pipeline("app-9", "propose"), [], "change:tickets"),
    ("pipeline-other-step", row("app-4"), pipeline("app-4", "tickets"), [], "change:tickets"),
    (
        "pipeline-beats-descendant",
        row("app-4"),
        pipeline("app-4", "propose"),
        [row("app-4.1", labels=["role:planner"])],
        "change:propose",
    ),
    ("plan", row("app-4"), {}, [row("app-4.1", labels=["role:planner"])], "change:plan"),
    ("replan", row("app-4"), {}, [row("app-4.1", labels=["role:replanner"])], "change:replan"),
    ("archive", row("app-4"), {}, [row("app-4.1", labels=["role:archiver"])], "change:archive"),
    (
        "plan-before-replan",
        row("app-4"),
        {},
        [row("app-4.1", labels=["role:replanner"]), row("app-4.2", labels=["role:planner"])],
        "change:plan",
    ),
    (
        "replan-before-archive",
        row("app-4"),
        {},
        [row("app-4.1", labels=["role:archiver"]), row("app-4.2", labels=["role:replanner"])],
        "change:replan",
    ),
    (
        "closed-plan-ignored",
        row("app-4"),
        {},
        [row("app-4.1", status="closed", labels=["role:planner"])],
        "change:tickets",
    ),
    ("change-merge", row("app-4"), spec(True), [], "change:change-merge"),
    (
        "change-merge-closed-descendant",
        row("app-4"),
        spec(True),
        [row("app-4.1", status="closed", labels=["role:planner"])],
        "change:change-merge",
    ),
    (
        "integration-with-open-descendant",
        row("app-4"),
        spec(True),
        [row("app-4.1", labels=["role:worker"])],
        "change:tickets",
    ),
    *[
        (
            f"malformed-status-{bad!r}-{role}",
            row("app-4"),
            spec(True),
            [row("app-4.1", status=bad, labels=[f"role:{role}"])],
            "change:change-merge",
        )
        for bad in ([], None, 1)
        for role in ("planner", "worker")
    ],
    ("integration-false", row("app-4"), spec(False), [], "change:tickets"),
    ("integration-wrong-type", row("app-4"), spec("yes"), [], "change:tickets"),
    (
        "req432_change_with_open_tickets",
        row("app-4"),
        {},
        [row("app-4.1", labels=["role:worker"])],
        "change:tickets",
    ),
    (
        "malformed-state",
        row("app-4"),
        {"pipeline": {"app": {"change_ticket": "app-4", "steps": "propose", "index": 0}}},
        [],
        "change:tickets",
    ),
]


def ids(cases):
    return [case[0] for case in cases]


def test_req431_review_ticket():
    r = row("app-4.2.1", labels=["role:reviewer"])
    assert classify(r) == "review"
    assert instance("app", r, "review", "ticket:review")["role"] == "reviewer"


def test_req431_same_id_two_repos():
    assert instance_id("a", "x-1") == "a:x-1"
    assert instance_id("b", "x-1") == "b:x-1"


def test_req431_instance_fields():
    r = row("app-1", title="Line one\nline two", labels=["role:worker", "needs-human"])
    assert instance("app", r, "ticket", "ticket:needs-human") == {
        "id": "app:app-1",
        "kind": "ticket",
        "repo": "app",
        "title": "Line one",
        "status": "needs-human",
        "step": "ticket:needs-human",
        "role": "worker",
    }
    assert instance("app", row(), "ticket", "ticket:start")["role"] is None


@pytest.mark.parametrize(
    ("r", "expected"),
    [
        pytest.param(row(labels=["needs-human"]), "needs-human", id="req431_hold_label_status"),
        pytest.param(row(labels=["awaiting-repo", "ready-to-merge"]), "ready-to-merge", id="order"),
        pytest.param(
            row(labels=["awaiting-repo", "awaiting-review", "needs-human"]),
            "needs-human",
            id="first",
        ),
        pytest.param(row(status="in_progress"), "in_progress", id="no-hold"),
        pytest.param(
            row(status="closed", labels=["awaiting-review"]), "awaiting-review", id="closed"
        ),
    ],
)
def test_status_of(r, expected):
    assert status_of(r) == expected


def test_hold_order_matches_beads():
    assert set(HOLD_ORDER) == beads.HOLD_LABELS


KIND_CASES = [
    ("question", row(), {}, [Q_HUMAN], "question"),
    (
        "question-mirror",
        row(),
        {},
        [{"id": "q", "db": "sys", "mirror": {"db": "app", "id": "app-1"}}],
        "question",
    ),
    ("question-other-repo", row(), {}, [{"id": "app-1", "db": "other"}], "ticket"),
    ("question-beats-review", row(), {"reviews": {"app:app-1": "app-0"}}, [Q_HUMAN], "question"),
    (
        "question-beats-wps",
        row("sys-3"),
        {"wps": {"sys-3": {}}},
        [{"id": "sys-3", "db": "sys"}],
        "question",
    ),
    (
        "work-package",
        row("sys-3"),
        {"wps": {"sys-3": {"db": "app", "epic": "app-2"}}},
        [],
        "work-package",
    ),
    (
        "work-package-beats-change",
        row("sys-3", issue_type="epic", labels=["change:x"]),
        {"wps": {"sys-3": {}}},
        [],
        "work-package",
    ),
    (
        "req431_change_ticket",
        row("app-4", issue_type="epic", labels=["change:export"]),
        {},
        [],
        "change",
    ),
    (
        "change-empty-parent",
        row("app-4", issue_type="epic", parent="", labels=["change:x"]),
        {},
        [],
        "change",
    ),
    (
        "change-beats-role",
        row("app-4", issue_type="epic", labels=["change:x", "role:reviewer"]),
        {},
        [],
        "change",
    ),
    (
        "change-with-parent",
        row("app-4", issue_type="epic", parent="app-1", labels=["change:x"]),
        {},
        [],
        "ticket",
    ),
    ("change-dotted-id", row("app-4.1", issue_type="epic", labels=["change:x"]), {}, [], "ticket"),
    ("change-not-epic", row("app-4", issue_type="task", labels=["change:x"]), {}, [], "ticket"),
    ("change-no-label", row("app-4", issue_type="epic"), {}, [], "ticket"),
    ("change-empty-name", row("app-4", issue_type="epic", labels=["change:"]), {}, [], "ticket"),
    (
        "change-parent-list",
        row("app-4", issue_type="epic", parent=[], labels=["change:x"]),
        {},
        [],
        "ticket",
    ),
    (
        "change-parent-dict",
        row("app-4", issue_type="epic", parent={}, labels=["change:x"]),
        {},
        [],
        "ticket",
    ),
    (
        "change-parent-zero",
        row("app-4", issue_type="epic", parent=0, labels=["change:x"]),
        {},
        [],
        "ticket",
    ),
    (
        "change-parent-false",
        row("app-4", issue_type="epic", parent=False, labels=["change:x"]),
        {},
        [],
        "ticket",
    ),
    ("review-role", row("app-4.2.1", labels=["role:reviewer"]), {}, [], "review"),
    ("review-state", row(), {"reviews": {"app:app-1": "app-0"}}, [], "review"),
    ("review-state-other-repo", row(), {"reviews": {"other:app-1": "app-0"}}, [], "ticket"),
    (
        "review-shared-record",
        row("app-3.1", metadata={"orch": {"v": 1, "review_of": "app-3"}}),
        {},
        [],
        "review",
    ),
    (
        "review-shared-record-not-parent",
        row("app-3.1", metadata={"orch": {"v": 1, "review_of": "app-9"}}),
        {},
        [],
        "ticket",
    ),
    ("ticket-epic", row("app-5", issue_type="epic"), {}, [], "ticket"),
    ("ticket", row(), {}, [], "ticket"),
    ("labels-mixed-types", row(labels=[7, "role:reviewer"]), {}, [], "review"),
    ("labels-int", row(labels=7), {}, [], "ticket"),
    ("labels-int-list", row(labels=[7]), {}, [], "ticket"),
    ("labels-dict", row(labels={"role:reviewer": 1}), {}, [], "ticket"),
]


@pytest.mark.parametrize(
    ("r", "state", "questions", "expected"),
    [case[1:] for case in KIND_CASES],
    ids=ids(KIND_CASES),
)
def test_kind_table(r, state, questions, expected):
    assert (
        classify(r, state=state, questions=questions, db="sys" if r["id"] == "sys-3" else "app")
        == expected
    )


@pytest.mark.parametrize("kind", ["ticket", "review", "work-package"])
@pytest.mark.parametrize(
    ("r", "expected"), [case[1:] for case in TICKET_CASES], ids=ids(TICKET_CASES)
)
def test_req432_ticket_step_table(kind, r, expected):
    assert step(r, kind) == expected


@pytest.mark.parametrize(
    ("r", "questions", "expected"), [case[1:] for case in QUESTION_CASES], ids=ids(QUESTION_CASES)
)
def test_req432_question_step_table(r, questions, expected):
    assert step(r, "question", questions=questions) == expected


@pytest.mark.parametrize(
    ("r", "state", "descendants", "expected"),
    [case[1:] for case in CHANGE_CASES],
    ids=ids(CHANGE_CASES),
)
def test_req432_change_step_table(r, state, descendants, expected):
    assert step(r, "change", state=state, descendants=descendants) == expected


def test_req432_every_step_is_a_flow_node(tmp_path):
    path = tmp_path / "orch.toml"
    path.write_text(
        "[workspace]\nsystem_repo='sys'\n[repos.sys]\npath='sys'\nbase_branch='develop'\n"
        "[roles.propose]\nkind='work'\nlevel='repo'\ntool='t'\n",
        encoding="utf-8",
    )
    doc = build(Config().load(path), "sys")
    nodes = {f"{level['level']}:{node['id']}" for level in doc["levels"] for node in level["nodes"]}
    outputs = (
        [step(r, kind) for _, r, _ in TICKET_CASES for kind in ("ticket", "review", "work-package")]
        + [step(r, "question", questions=q) for _, r, q, _ in QUESTION_CASES]
        + [step(r, "change", state=s, descendants=d) for _, r, s, d, _ in CHANGE_CASES]
    )
    assert len(outputs) == 3 * len(TICKET_CASES) + len(QUESTION_CASES) + len(CHANGE_CASES)
    assert set(outputs) <= nodes


def test_work_package_needs_system_repo():
    assert classify(row("sys-3"), state={"wps": {"sys-3": {}}}, db="app") == "ticket"
