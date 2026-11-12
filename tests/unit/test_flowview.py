"""Pure graph classification of `services.flowview` (REQ-430..435, REQ-438, REQ-659, REQ-660).

The cases of `kind_of`, `step_of`, `loops_of`, `path_of`, `queue_positions`, `select` and
`closure` moved here from test_graph.py, test_graph_relations.py and test_graph_overlay.py under
their old names. The tables keep their legacy dict rows and state dicts; `facts_of` turns them
into `RowFacts` and `GraphFacts`, the way the builder gathers them (labels checked, ids checked).
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from beads_orch.app.flowdef import build
from beads_orch.core.flowdef import validate
from beads_orch.platform.config import Config
from beads_orch.services.flowview import (
    ChangeRecord,
    GraphFacts,
    JournalStep,
    PipelineRun,
    QuestionFacts,
    Relation,
    RowFacts,
    Scope,
    WorkPackage,
    closure,
    kind_of,
    loops_of,
    path_of,
    project_graph,
    select,
    step_of,
)
from beads_orch.services.readmodel import ApprovalView

ROLE_KINDS = {
    "reviewer": "review",
    "planner": "plan",
    "replanner": "replan",
    "archiver": "openspec-archive",
    "worker": "work",
}


def rf(db, r, state=None):
    """The builder's reading of a legacy dict row: only well-typed values reach `RowFacts`."""
    state = state or {}
    labels = r.get("labels")
    labels = tuple(x for x in labels if isinstance(x, str)) if isinstance(labels, list) else ()
    role = next((x[5:] for x in labels if x.startswith("role:")), None)
    parent = r.get("parent")
    if parent is not None and not isinstance(parent, str):
        parent = repr(parent)  # any non-empty parent
    status = r.get("status")
    reason = r.get("close_reason")
    deps = tuple(
        (d["id"], d["dependency_type"])
        for d in r.get("dependencies", ())
        if isinstance(d.get("id"), str) and isinstance(d.get("dependency_type"), str)
    )
    key = f"{db}:{r['id']}"
    reviews = state.get("reviews", {})
    return RowFacts(
        db=db,
        id=r["id"],
        title=r.get("title", ""),
        status=status if isinstance(status, str) else None,
        labels=labels,
        issue_type=r.get("issue_type", ""),
        parent=parent,
        close_reason=reason if isinstance(reason, str) else None,
        dependencies=deps,
        role=role,
        role_kind=ROLE_KINDS.get(role) if role else None,
        local_review_of=reviews.get(key),
        local_reviews=tuple(
            k.split(":", 1)[1] for k, v in reviews.items() if f"{db}:{r['id']}" == f"{db}:{v}"
        ),
        is_work_package=r["id"] in state.get("wps", {}),
    )


def facts_of(rows_by_db, *, state=None, questions=(), system="sys", root_db=None, **extra):
    state = state or {}
    runs = []
    for db, run in state.get("pipeline", {}).items():
        steps, index = run.get("steps"), run.get("index")
        ok = isinstance(steps, list) and isinstance(index, int) and 0 <= index < len(steps)
        runs.append(PipelineRun(db, run.get("change_ticket"), steps[index] if ok else None))
    changes = tuple(
        ChangeRecord(
            "app" if key.startswith("app:") else key.split(":")[0],
            key.split(":", 1)[1],
            rec.get("change_ticket"),
            rec.get("integration") is True,
            tuple(rec.get("tickets", {})),
            rec.get("node"),
            (rec.get("archive") or {}).get("ticket"),
            (rec.get("archive") or {}).get("node"),
        )
        for key, rec in state.get("specs", {}).items()
    )
    wps = tuple(
        WorkPackage(
            k,
            v.get("epic") if isinstance(v, dict) else None,
            v.get("db") if isinstance(v, dict) else None,
        )
        for k, v in state.get("wps", {}).items()
    )
    qs = tuple(
        QuestionFacts(
            db=q["db"],
            id=q["id"],
            answerer=q.get("answerer") if isinstance(q.get("answerer"), str) else None,
            answered=isinstance(q.get("answer"), str) and bool(q["answer"]),
            blocks=q.get("blocks"),
            mirror_db=(q.get("mirror") or {}).get("db"),
            mirror_id=(q.get("mirror") or {}).get("id"),
        )
        for q in questions
    )
    return GraphFacts(
        rows={db: tuple(rf(db, r, state) for r in rows) for db, rows in rows_by_db.items()},
        root_db=root_db,
        system=system,
        changes=changes,
        runs=tuple(runs),
        questions=qs,
        work_packages=wps,
        **extra,
    )


def row(tid="app-1", **kwargs):
    return {"id": tid, "title": "Example", "status": "open", "labels": [], **kwargs}


def classify(r, *, state=None, questions=(), db="app"):
    facts = facts_of({db: [r]}, state=state, questions=questions)
    return kind_of(facts.rows[db][0], facts)


def step(r, kind="ticket", *, state=None, questions=(), descendants=None, db="app", approval=None):
    facts = facts_of({db: [r, *(descendants or [])]}, state=state, questions=questions)
    return step_of(facts.rows[db][0], kind, facts, approval)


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
    assert classify(row("app-4.2.1", labels=["role:reviewer"])) == "review"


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
    ("review-state", row(), {"reviews": {"app:app-1": "app-0"}}, [], "review"),
    ("review-state-other-repo", row(), {"reviews": {"other:app-1": "app-0"}}, [], "ticket"),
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


def test_kind_review_from_shared_record():
    # The shared record naming the parent reaches kind_of as `reviews`; the builder checked it.
    r = RowFacts("app", "app-3.1", reviews="app-3")
    assert kind_of(r, GraphFacts({"app": (r,)}, None, "sys")) == "review"
    r = RowFacts("app", "app-3.1")
    assert kind_of(r, GraphFacts({"app": (r,)}, None, "sys")) == "ticket"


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


@pytest.mark.parametrize(
    ("approval", "expected"),
    [
        *[
            (ApprovalView(kind, False), "ticket:merge")
            for kind in ("change-branch", "approved", "off", "policy-auto")
        ],
        *[
            (ApprovalView(kind, True), "ticket:human-approval")
            for kind in ("required", "policy-human")
        ],
        (ApprovalView("undecided", False), "ticket:approval"),
        (None, "ticket:approval"),
    ],
    ids=lambda v: v.kind if isinstance(v, ApprovalView) else str(v),
)
def test_req660_ready_to_merge_by_approval_view(approval, expected):
    assert step(row(labels=["ready-to-merge"]), approval=approval) == expected


def _noded(r, node):
    return replace(rf("app", r), node=node)


def test_req666_ticket_at_human_approval():
    r = row(labels=["ready-to-merge"])
    facts = facts_of({"app": [r]})
    approved = ApprovalView("approved", False)  # the label rules would say ticket:merge
    assert step_of(_noded(r, "human-approval"), "ticket", facts, approved) == (
        "ticket:human-approval"
    )


def test_req666_review_unit():
    r = row(labels=["awaiting-review"])
    facts = facts_of({"app": [r]})
    assert step_of(_noded(r, "run"), "review", facts) == "review:run"


def test_req666_row_without_a_record():
    assert step(row()) == "ticket:start"


def test_req660_hold_wins():
    r = row(labels=["ready-to-merge", "needs-human"])
    assert step(r, approval=ApprovalView("approved", False)) == "ticket:needs-human"


def test_req659_change_merge_from_record():
    change = row("app-4", issue_type="epic", labels=["change:x"])
    facts = facts_of({"app": [change]}, state=spec(True))
    assert step_of(facts.rows["app"][0], "change", facts, None) == "change:change-merge"


def test_req659_far_end_change():
    blocked = row("app-9", dependencies=[{"id": "app-4", "dependency_type": "blocks"}])
    change = row("app-4", issue_type="epic", labels=["change:x"])
    plan = row("app-4.1", labels=["role:planner"])
    facts = facts_of({"app": [blocked, change, plan]}, root_db="app")
    view = project_graph(facts, {}, [], Scope(ticket="app-9"))
    assert [i.id for i in view.instances] == ["app:app-4", "app:app-9"]
    far = view.instances[0]
    assert (far.kind, far.step) == ("change", "change:plan")
    assert view.relations == (Relation("app:app-9", "blocks", "app:app-4"),)


def _record(**fields):
    return {"specs": {"app:openspec/changes/x": {"change_ticket": "app-4", **fields}}}


def test_req690_change_merge():
    change = row("app-4", issue_type="epic", labels=["change:x"])
    plan = row("app-4.1", labels=["role:planner"])  # the REQ-432 rules would say change:plan
    state = {**_record(node="change-merge"), **pipeline("app-4", "propose")}
    assert step(change, "change", state=state, descendants=[plan]) == "change:change-merge"


def test_req690_archive_running():
    archive = row("app-4.2", labels=["role:archiver"])
    state = _record(archive={"ticket": "app-4.2", "node": "run"})
    assert step(archive, state=state) == "archive:run"


def test_req690_proposal_without_a_record():
    change = row("app-4", issue_type="epic", labels=["change:x"])
    assert step(change, "change", state=pipeline("sys-1", "propose")) == "change:tickets"
    change = row("sys-1", issue_type="epic", labels=["change:x"])
    assert step(change, "change", state=pipeline("sys-1", "propose")) == "change:propose"
    archive = row("app-4.2", labels=["role:archiver"])
    assert step(archive) == "change:archive"


# --- selection and relations (test_graph_relations.py) ---


def rel(frm, to, kind):
    return Relation(frm, kind, to)


def picked_ids(selected):
    return sorted(f"{db}:{r.id}" for db, rows in selected.items() for r in rows)


def full(rows_by_db, **kw):
    facts = facts_of(rows_by_db, **kw)
    return list(closure(facts, facts.rows)[1])


def lrow(tid, status="open", labels=(), **kwargs):
    return {"id": tid, "title": tid, "status": status, "labels": list(labels), **kwargs}


def test_req430_live_work():
    rows = {
        "app": [
            lrow("app-1"),
            lrow("app-2", "closed", ["ready-to-merge"]),
            lrow("app-3", "closed"),
        ]
    }
    assert picked_ids(select(facts_of(rows), Scope())) == ["app:app-1", "app:app-2"]


def test_req430_one_ticket_tree():
    rows = {
        "app": [
            lrow("app-4"),
            lrow("app-4.1", "closed"),
            lrow("app-4.2"),
            lrow("app-9"),
        ]
    }
    facts = facts_of(rows, root_db="app")
    picked = select(facts, Scope(ticket="app-4.2"))
    assert picked_ids(picked) == ["app:app-4", "app:app-4.1", "app:app-4.2"]
    with pytest.raises(LookupError):
        select(facts, Scope(ticket="zzz-1"))


def test_req430_far_end_added():
    rows = {
        "app": [
            lrow("app-4"),
            lrow(
                "app-4.2",
                dependencies=[{"id": "app-7", "dependency_type": "blocks"}],
            ),
            lrow("app-7", "closed"),
            lrow("app-8", dependencies=[{"id": "app-7", "dependency_type": "blocks"}]),
        ]
    }
    facts = facts_of(rows, root_db="app")
    sel, rs = closure(facts, select(facts, Scope(ticket="app-4")))
    assert picked_ids(sel) == ["app:app-4", "app:app-4.2", "app:app-7"]
    assert rel("app:app-4.2", "app:app-7", "blocks") in rs
    assert all(r.frm != "app:app-8" for r in rs)


def test_req430_change_across_repos():
    rows = {
        "sys": [lrow("sys-1", labels=["change:export"]), lrow("sys-2")],
        "app": [
            lrow("app-5", "closed", ["change:export"]),
            lrow("app-5.1", "closed"),
            lrow("app-6"),
        ],
    }
    facts = facts_of(rows)
    assert picked_ids(select(facts, Scope(change="export"))) == [
        "app:app-5",
        "app:app-5.1",
        "sys:sys-1",
    ]
    for bad in ("nope", "a b"):
        with pytest.raises(LookupError):
            select(facts, Scope(change=bad))


def test_req433_backlog_finding():
    rows = {
        "app": [
            lrow("app-1"),
            lrow("app-2", dependencies=[{"id": "app-1", "dependency_type": "discovered-from"}]),
        ]
    }
    assert full(rows) == [rel("app:app-2", "app:app-1", "discovered-from")]


def test_req433_review_mapping_from_beads():
    rows = {"app": [lrow("app-1"), lrow("app-1.1"), lrow("app-1.2")]}
    state = {"reviews": {"app:app-1.1": "app-1"}}
    out = full(rows, state=state)
    assert rel("app:app-1.1", "app:app-1", "reviews") in out
    assert rel("app:app-1.1", "app:app-1", "parent") in out


def test_req433_delegated_work_package():
    rows = {"sys": [lrow("sys-3")], "app": [lrow("app-9")]}
    state = {"wps": {"sys-3": {"db": "app", "epic": "app-9"}}}
    assert full(rows, state=state) == [rel("sys:sys-3", "app:app-9", "delegates")]


def test_req635_broken_entry_skipped():
    rows = {"sys": [lrow("sys-2"), lrow("sys-3")], "app": [lrow("app-9")]}
    state = {"wps": {"sys-2": "app", "sys-3": {"db": "app", "epic": "app-9"}}}
    assert full(rows, state=state) == [rel("sys:sys-3", "app:app-9", "delegates")]


def test_req433_question_blocks_ticket():
    rows = {"app": [lrow("app-1"), lrow("app-2")], "sys": [lrow("sys-8")]}
    qs = [{"id": "app-2", "db": "app", "blocks": "app-1", "mirror": {"db": "sys", "id": "sys-8"}}]
    assert full(rows, questions=qs) == [
        rel("app:app-2", "app:app-1", "asks"),
        rel("sys:sys-8", "app:app-2", "mirrors"),
    ]


def test_plans_relation_from_spec_record():
    rows = {"app": [lrow("app-4"), lrow("app-4.1")]}
    state = {
        "specs": {
            "app:openspec/changes/x": {"change_ticket": "app-4", "tickets": {"app-4.1": ["1.1"]}}
        }
    }
    assert rel("app:app-4", "app:app-4.1", "plans") in full(rows, state=state)


def test_review_of_not_parent_gives_no_reviews_relation():
    # A shared record naming a ticket that is not the row's parent reaches the facts as None.
    rows = {"app": [lrow("app-5"), lrow("app-1.1"), lrow("app-1")]}
    assert not [r for r in full(rows) if r.rel == "reviews"]


def test_row_parent_failing_id_check_falls_back_to_dotted_id():
    rows = {"app": [lrow("app-1"), lrow("app-1.2", parent="bad id")]}
    assert full(rows) == [rel("app:app-1.2", "app:app-1", "parent")]
    rows = {"app": [lrow("app-1"), lrow("app-1.2", parent="app-1")]}
    assert full(rows) == [rel("app:app-1.2", "app:app-1", "parent")]


def test_equal_inputs_in_any_order_give_equal_relations():
    base = [
        lrow("app-1"),
        lrow("app-1.1", dependencies=[{"id": "app-2", "dependency_type": "blocks"}]),
        lrow("app-1.2", dependencies=[{"id": "app-2", "dependency_type": "related"}]),
        lrow("app-2"),
    ]
    shuffled = base[::-1]
    assert full({"app": base}) == full({"app": shuffled})
    assert full({"app": base}) == sorted(full({"app": base}), key=lambda r: (r.frm, r.rel, r.to))


# --- loops, path and queue overlays (test_graph_overlay.py) ---


@pytest.fixture
def document(tmp_path):
    config = tmp_path / "orch.toml"
    config.write_text(
        "[workspace]\nsystem_repo='app'\n[repos.app]\npath='app'\nbase_branch='develop'\n"
        "[repos.app.pipeline]\nsteps=['propose']\n"
        "[roles.propose]\nkind='work'\nlevel='repo'\ntool='t'\n",
        encoding="utf-8",
    )
    cfg = Config().load(config)
    # The helper accepts node sequences directly; exercise repeated step names too.
    cfg.pipelines["app"]["steps"] = ["propose", "propose"]
    return build(cfg, "app")


def orow(tid="app-3", **fields):
    return RowFacts("app", tid, title="Example", **fields)


def checked_instance(document, r, *, db="app", kind="ticket", **overlays):
    result = {
        "id": f"{db}:{r.id}",
        "kind": kind,
        "repo": db,
        "title": r.title,
        "status": "open",
        "step": "ticket:start",
        "role": None,
    }
    result.update({name: value for name, value in overlays.items() if value is not None})
    document["instances"] = [result]
    assert validate(document) == []
    return result


def path(document, lines, *, r=None, kind="ticket", spec_key=None):
    steps = frozenset(
        f"{level['level']}:{node['id']}" for level in document["levels"] for node in level["nodes"]
    )
    pipeline_level = next(level for level in document["levels"] if level["level"] == "pipeline")
    r = orow() if r is None else r
    facts = GraphFacts(
        {"app": (r,)},
        None,
        "app",
        journal=tuple(lines),
        steps=steps,
        pipeline_nodes=tuple(node["id"] for node in pipeline_level["nodes"]),
    )
    result = path_of(r, kind, facts, spec_key)
    checked_instance(document, r, kind=kind, path=list(result) if result else None)
    return result


def line(**fields):
    return JournalStep(
        **{
            "type": "agent",
            "ticket": "app-3",
            "repo": "app",
            "agent_kind": "work",
            "start": "2026-10-31T01:00:00Z",
            "end": "2026-10-31T01:02:00Z",
            "duration_s": 120,
            "outcome": "done",
            **fields,
        }
    )


def test_req434_sendback_count(document):
    r = orow(shared_loops={"sendbacks": 2, "attempts": 1}, local_loops={"attempts": 0})
    counts = loops_of(r)
    assert counts == {"attempts": 1, "review-rounds": 0, "sendbacks": 2, "replans": 0}
    checked_instance(document, r, loops=counts)


@pytest.mark.parametrize(
    ("shared", "local", "expected"),
    [
        ({"attempts": 1}, {"attempts": 3, "review_rounds": 2}, (3, 2, 0, 0)),
        ({"review_rounds": 4}, None, (0, 4, 0, 0)),
        (None, {"attempts": 2, "replans": 1}, (2, 0, 0, 1)),
        (None, {"sendbacks": 2}, (0, 0, 2, 0)),  # shared record unreadable: the builder gives None
        (
            {"attempts": True, "review_rounds": -1, "sendbacks": "2"},
            {"attempts": False, "review_rounds": 2.5, "sendbacks": -3, "replans": 1},
            (0, 0, 0, 1),
        ),
    ],
)
def test_req434_checked_counter_maxima(document, shared, local, expected):
    r = orow(shared_loops=shared, local_loops=local)
    counts = loops_of(r)
    assert counts == dict(
        zip(("attempts", "review-rounds", "sendbacks", "replans"), expected, strict=True)
    )
    checked_instance(document, r, loops=counts)


def test_req434_path_from_journal(document):
    agent = line()
    gate = line(
        type="gate",
        gate_scope="attempt",
        start="2026-10-31T01:02:00Z",
        end="2026-10-31T01:02:40Z",
        duration_s=40,
        outcome="passed",
    )
    assert path(document, [agent, gate]) == tuple(
        dict(
            step=step_name,
            start=source.start,
            end=source.end,
            duration_s=source.duration_s,
            outcome=outcome,
        )
        for source, step_name, outcome in (
            (agent, "ticket:implement", "done"),
            (gate, "ticket:attempt-gate", "passed"),
        )
    )


def test_req434_no_data(document):
    r = orow()
    counts = loops_of(r)
    measured = path(document, [])
    assert counts is None and measured is None
    result = checked_instance(document, r, loops=counts, path=measured)
    assert "loops" not in result and "path" not in result


@pytest.mark.parametrize(
    ("fields", "step_name"),
    [
        ({"agent_kind": "review"}, "ticket:review"),
        ({"agent_kind": "replan"}, "ticket:replan"),
        ({"agent_kind": "plan"}, "change:plan"),
        ({"agent_kind": "openspec-archive"}, "ticket:implement"),
        ({"type": "gate", "gate_scope": "integration"}, "ticket:merge"),
        ({"type": "gate", "gate_scope": "full"}, "ticket:merge"),
        ({"type": "gate", "gate_scope": "attempt"}, "ticket:attempt-gate"),
    ],
)
def test_req434_journal_step_mapping(document, fields, step_name):
    result = path(document, [line(**fields)])
    assert result is not None and [record["step"] for record in result] == [step_name]


@pytest.mark.parametrize(
    "fields",
    [
        {"repo": "other"},
        {"ticket": "app-4"},
        {"type": "unknown"},
        {"agent_kind": None},
        {"type": "gate", "gate_scope": None},
        {"start": None},
        {"end": 123},
        {"outcome": None},
        {"duration_s": True},
        {"duration_s": -1},
        {"duration_s": "120"},
        {"duration_s": float("nan")},
        {"duration_s": float("inf")},
    ],
)
def test_req434_unusable_journal_line(document, fields):
    assert path(document, [line(**fields)]) is None


@pytest.mark.parametrize(
    ("kind", "spec_key", "fields", "expected"),
    [
        ("change", "app:openspec/changes/x", {}, "pipeline:1-propose"),
        ("ticket", "app:openspec/changes/x", {}, None),
        ("change", None, {}, None),
        ("change", "app:openspec/changes/y", {}, None),
        ("change", "app:openspec/changes/x", {"step": "missing"}, None),
        ("change", "app:openspec/changes/x", {"step": None}, None),
        ("change", "app:openspec/changes/x", {"repo": "other"}, None),
    ],
)
def test_req434_pipeline_path(document, kind, spec_key, fields, expected):
    source = dict(type="pipeline", change="app:openspec/changes/x", step="propose")
    source.update(fields)
    result = path(document, [line(**source)], kind=kind, spec_key=spec_key)
    assert ([record["step"] for record in result] if result else None) == (
        [expected] if expected else None
    )


def test_req434_step_outside_document(document):
    r = orow()
    facts = GraphFacts({"app": (r,)}, None, "app", journal=(line(),))
    assert path_of(r, "ticket", facts, None) is None


def queue_of(view):
    return {i.id: i.queue for i in view.instances}


def test_req435_same_order_as_orch_queue(document):
    rows = {"app": [lrow("app-5"), lrow("app-3"), lrow("app-9")], "other": [lrow("other-1")]}
    orders = [("app", ("app-5", "app-3")), ("other", ("other-1",))]
    positions = queue_of(project_graph(facts_of(rows), {}, orders, Scope()))
    assert positions == {"app:app-5": 1, "app:app-3": 2, "app:app-9": None, "other:other-1": 3}
    for db, tid in (("app", "app-5"), ("other", "other-1")):
        checked_instance(document, RowFacts(db, tid), db=db, queue=positions[f"{db}:{tid}"])
    absent = checked_instance(document, orow("app-9"), queue=positions["app:app-9"])
    assert "queue" not in absent


def test_req435_same_order():
    rows = {"app": [lrow("app-3"), lrow("app-5")]}
    view = project_graph(facts_of(rows), {}, [("app", ("app-5", "app-3"))], Scope())
    assert queue_of(view) == {"app:app-3": 2, "app:app-5": 1}


def test_req435_below_a_running_ticket():
    rows = {"app": [lrow("app-6"), lrow("app-6.1", "in_progress")]}
    view = project_graph(facts_of(rows), {}, [("app", ("app-6",))], Scope())
    assert queue_of(view) == {"app:app-6": 1, "app:app-6.1": None}


# --- security and edge cases of the finished change (REQ-437, REQ-659, REQ-660) ---


@pytest.mark.parametrize(
    "reason",
    [
        "Conflict, then Merged into develop",
        " Merged into develop",
        "merged into develop",
        "Not Merged into develop",
        "x\nMerged into develop",
        "Change merged into",
    ],
)
def test_req437_close_reason_is_compared_by_its_prefix_only(reason):
    assert step(row(status="closed", close_reason=reason)) == "ticket:closed"


def test_req660_closed_ready_to_merge_row_without_approval_view_stands_at_approval():
    r = row(status="closed", labels=["ready-to-merge"])
    assert step(r, approval=None) == "ticket:approval"


def test_req437_ids_failing_the_check_never_become_a_relation_end():
    bad = ("-evil", "--all", "bad id;rm", "a\nb")
    keep = lrow("app-2")
    rows = {"app": [lrow("app-1"), keep], "sys": [lrow("sys-1")]}
    for b in bad:
        rows["app"] += [
            lrow(b, parent="app-1", dependencies=[{"id": "app-1", "dependency_type": "blocks"}])
        ]
        rows["app"][0]["dependencies"] = [
            *rows["app"][0].get("dependencies", ()),
            {"id": b, "dependency_type": "blocks"},
        ]
        rows["sys"].append(lrow(b))
    rows["app"][0]["dependencies"].append({"id": "app-2", "dependency_type": "blocks"})
    rows["app"][0]["parent"] = bad[0]
    facts = facts_of(
        rows,
        questions=[
            {"id": "app-2", "db": "app", "blocks": b, "mirror": {"db": "app", "id": b}} for b in bad
        ]
        + [
            {"id": b, "db": "app", "blocks": "app-1", "mirror": {"db": "app", "id": "app-1"}}
            for b in bad
        ],
    )
    reviews_bad = {
        db: tuple(replace(r, reviews=bad[0]) if r.id == "app-1" else r for r in rs)
        for db, rs in facts.rows.items()
    }
    facts = replace(
        facts,
        rows=reviews_bad,
        changes=tuple(
            ChangeRecord("app", f"k{n}", b, False, (b, "app-2")) for n, b in enumerate(bad)
        )
        + (ChangeRecord("app", "ok", "app-1", False, (*bad, "app-2")),),
        work_packages=tuple(WorkPackage(b, "app-1", "app") for b in bad)
        + tuple(WorkPackage("sys-1", b, "app") for b in bad),
    )
    relations = closure(facts, facts.rows)[1]
    assert set(relations) == {
        Relation("app:app-1", "blocks", "app:app-2"),
        Relation("app:app-1", "plans", "app:app-2"),
    }
