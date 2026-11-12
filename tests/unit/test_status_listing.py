"""`orch status` lists a ticket that carries both needs-human and human-task once (beads-orch-kt6r)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.app import readmodel
from beads_orch.app.cli import pipeline as cli_pipeline
from beads_orch.app.cli import questions, status
from beads_orch.app.loop import order
from beads_orch.platform import schedule
from beads_orch.platform.config import C
from beads_orch.services.readmodel import Facts, Need, RepoFacts, TicketFacts, project


def test_ticket_with_both_labels_is_listed_once(monkeypatch, capsys):
    db = "csaf-toolkit"
    tickets = (
        TicketFacts(
            db=db,
            id="hold-1",
            title="Pipeline held at release",
            labels=("needs-human", "human-task"),
        ),
        TicketFacts(db=db, id="task-2", title="Write docs", labels=("human-task",)),
    )
    model = project(Facts((RepoFacts(db=db, tickets=tickets),), Need.CLOSED))
    monkeypatch.setattr(readmodel, "build", lambda s, need, **kw: model)
    monkeypatch.setattr("beads_orch.app.cli.parser.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.checks.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.show.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.pipeline.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.candidates.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.control.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.metrics.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.status.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.approve.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.questions.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.work.load_state", lambda: {})
    monkeypatch.setattr(
        "beads_orch.app.cli.parser.question_repo",
        lambda: SimpleNamespace(questions=lambda *a: iter(())),
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.questions.question_repo",
        lambda: SimpleNamespace(questions=lambda *a: iter(())),
    )
    monkeypatch.setattr(status, "_inflight_lines", lambda *a: [])
    monkeypatch.setattr(status, "_pipeline_lines", lambda *a: [])
    monkeypatch.setattr(status, "_job_lines", lambda s: ([], set()))
    monkeypatch.setattr("beads_orch.app.loop.order.read_ready", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.read_ready", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.run.read_ready", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.recovery._orphaned_in_progress", lambda **kw: [])
    monkeypatch.setattr("beads_orch.app.loop.run._orphaned_in_progress", lambda **kw: [])
    monkeypatch.setattr("beads_orch.app.loop.recovery._claimed_in_progress", lambda o: [])
    monkeypatch.setattr("beads_orch.app.loop.run._claimed_in_progress", lambda o: [])
    monkeypatch.setattr(status, "_activity_lines", lambda now: [])
    monkeypatch.setattr(status, "_refusal_line", lambda: None)
    monkeypatch.setattr(status, "_merge_refusal_line", lambda: None)
    monkeypatch.setattr(status, "_changes_lines", lambda m: [])
    monkeypatch.setattr(schedule, "settings_path", lambda: Path("/nonexistent/schedule.json"))
    monkeypatch.setattr(schedule, "load", lambda path: None)
    monkeypatch.setattr(C, "tools", {}, raising=False)

    status.cmd_status(None)
    out = capsys.readouterr().out

    assert "1 need you, 2 human tasks" in out
    assert out.count("   hold-1: ") == 1
    assert out.count("   task-2: ") == 1


RUN = "a" * 12
CHANGE_Y = {
    "name": "y",
    "key": "app:changes/y",
    "change_ticket": "app-1",
    "plan": "app-2",
    "run": RUN,
}
CHANGE_X = CHANGE_Y | {"name": "x", "key": "app:changes/x", "plan": "app-9"}
BUGS_WAIT = {
    "format": "bugs",
    "epic": "app-3",
    "tickets": {},
    "slot": "waiting",
    "slot_since": "2026-11-01T10:00:00Z",
}


def _flight_lines(monkeypatch, state, limit):
    """`orch status` lines for the repo `app` with a pipeline of `max_changes = limit`."""
    from beads_orch.app import admission as slots
    from beads_orch.app.pipeline import run as pipeline

    monkeypatch.setattr(C, "pipelines", {"app": {"max_changes": limit}}, raising=False)
    monkeypatch.setattr(C, "general", {"wip_limit": 2}, raising=False)
    monkeypatch.setattr(pipeline, "pipeline_repos", lambda: ["app"])
    monkeypatch.setattr(slots, "open_issues", lambda db: [])
    monkeypatch.setattr(C, "repos", {"app": {}}, raising=False)
    monkeypatch.setattr(readmodel, "all_dbs", lambda: ["app"])
    monkeypatch.setattr(readmodel, "open_issues", lambda db: [])
    monkeypatch.setattr(readmodel, "runs", lambda s: {})
    monkeypatch.setattr("beads_orch.app.loop.order.read_ready", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.read_ready", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.run.read_ready", lambda: {})
    monkeypatch.setattr(order, "dispatchable", lambda *a, **kw: [])
    return status._pipeline_lines(readmodel.build(state, Need.NONE))


@pytest.mark.parametrize(
    "state,limit,expected",
    [
        ({"pipeline": {"app": {"in_flight": [CHANGE_Y, CHANGE_X]}}}, 2, "app 2/2 (y, x)"),
        ({"pipeline": {"app": {"in_flight": [CHANGE_Y, CHANGE_X]}}}, 1, "app 2/1 (y, x)"),
        (
            {
                "pipeline": {"app": {"in_flight": [CHANGE_Y]}},
                "specs": {
                    "app:replan/app-7": {"format": "replan", "epic": "app-8"},
                    "app:bug-batch/gate-output": BUGS_WAIT,
                },
            },
            2,
            "app 2/2 (y, replan-app-7); waiting: bugs-gate-output",
        ),
        ({}, 2, None),
    ],
    ids=["Two changes in flight", "Over the limit", "Every kind and a waiting unit", "None"],
)
def test_changes_in_flight_line(monkeypatch, state, limit, expected):
    lines = _flight_lines(monkeypatch, state, limit)
    got = [x for x in lines if x.startswith("Changes in flight:")]
    assert got == ([f"Changes in flight: {expected}"] if expected else [])


def test_pipeline_shows_every_kind_and_the_waiting_unit(monkeypatch):
    from beads_orch.app import admission as slots
    from beads_orch.app.pipeline import run as pipeline

    monkeypatch.setattr(
        C, "pipelines", {"app": {"steps": ["plan"], "max_changes": 3}}, raising=False
    )
    monkeypatch.setattr(pipeline, "pipeline_repos", lambda: ["app"])
    monkeypatch.setattr(slots, "open_issues", lambda db: [])
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.next_batch", lambda s, db, run, live: (None, ["none"])
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.next_batch", lambda s, db, run, live: (None, ["none"])
    )
    state = {
        "pipeline": {"app": {"v": 1, "in_flight": [CHANGE_X]}},
        "specs": {
            "app:bug-batch/gate-output": {"format": "bugs", "epic": "app-3", "tickets": {}},
            "app:replan/r-7": {"format": "replan", "epic": "app-8"},
            "app:bug-batch/docs-fixes": BUGS_WAIT,
        },
    }
    lines = cli_pipeline._pl_table(state, "app", True)
    assert (
        "In flight (3 of 3): x (plan app-9), bugs-gate-output (bug batch), replan-r-7 (mini change)"
    ) in lines
    assert "Waiting for a slot: bugs-docs-fixes" in lines
    doc = cli_pipeline._pl_json(state, "app", True)
    assert [(u["name"], u["kind"]) for u in doc["in_flight"]] == [
        ("x", "change"),
        ("bugs-gate-output", "bugs"),
        ("replan-r-7", "replan"),
    ]
    assert doc["in_flight"][0]["plan"] == "app-9"
    assert doc["slot_waiting"] == [
        {
            "key": "app:bug-batch/docs-fixes",
            "name": "bugs-docs-fixes",
            "kind": "bugs",
            "priority": 2,
            "since": "2026-11-01T10:00:00Z",
        }
    ]


# The question folder of the previous release: one file per question, no `version` or `schema`
# key, some keys absent (REQ-636). The golden text below was printed by that release.
OLDER_QUESTIONS = [
    {
        "id": "csaf-q1",
        "db": "csaf",
        "blocks": "csaf-1",
        "question": "Keep the old API?",
        "context": "Two callers use it.",
        "options": {"A": "keep", "B": "drop"},
        "suggest": "A",
        "answerer": "human",
        "asked_for": "human",
        "asked_at": "2026-11-01 09:00",
        "answer": None,
        "mirror": None,
    },
    {
        "id": "csaf-q2",
        "db": "csaf",
        "blocks": "csaf-2",
        "question": "Which flag name?",
        "options": {},
        "suggest": "",
        "answerer": "human",
        "asked_for": "human",
        "asked_at": "2026-11-01 10:00",
        "answer": None,
        "mirror": None,
        "notify_deferred": True,
        "triage_role": "answer-opus",
    },
    {
        "id": "csaf-q3",
        "db": "csaf",
        "blocks": "csaf-1",
        "question": "May I edit a.py?",
        "options": {},
        "suggest": "",
        "answerer": "opus",
        "asked_for": "human",
        "asked_at": "2026-11-01 11:00",
        "answer": "A) yes",
        "answered_by": "architect",
        "answered_at": "2026-11-01 11:05",
        "general": False,
        "mirror": None,
        "triage_role": "answer-opus",
        "notify_deferred": False,
    },
    {
        "id": "csaf-q4",
        "db": "csaf",
        "blocks": "csaf-1",
        "question": "May I edit a.py?",
        "options": {},
        "suggest": "",
        "answerer": "human",
        "asked_for": "human",
        "asked_at": "2026-11-02 08:00",
        "answer": "same as csaf-q3: A) yes",
        "answered_by": "orch",
        "answered_at": "2026-11-02 08:00",
        "general": False,
        "mirror": None,
        "reused_from": "csaf-q3",
    },
    {
        "id": "csaf-q5",
        "db": "csaf",
        "blocks": "csaf-3",
        "question": "Ship it?",
        "options": {},
        "suggest": "",
        "answerer": "human",
        "asked_for": "human",
        "asked_at": "2026-11-02 09:00",
        "answer": "yes",
        "answered_by": "human",
        "answered_at": "2026-11-02 09:30",
        "general": False,
        "mirror": None,
    },
]

OLDER_ALL = """\
[csaf-q1] (csaf, blocks csaf-1) Keep the old API?
  Context: Two callers use it.
  A) keep
  B) drop
  Suggested: A

[csaf-q2] (csaf, blocks csaf-2) Which flag name?
  Asked for: human (triaged to answer-opus)"""

OLDER_TRIAGED = """\
[csaf-q4] (csaf, blocks csaf-1) May I edit a.py?
  Answer (orch, 2026-11-02 08:00): same as csaf-q3: A) yes

[csaf-q3] (csaf, blocks csaf-1) May I edit a.py?
  Asked for: human (triaged to answer-opus)
  Answer (architect, 2026-11-01 11:05): A) yes"""


@pytest.mark.req("REQ-636")
def test_req636_files_of_an_older_orch(tmp_path, monkeypatch, capsys):
    import json

    monkeypatch.setattr(C, "qdir", tmp_path / "questions", raising=False)
    C.qdir.mkdir()
    for q in OLDER_QUESTIONS:
        (C.qdir / f"{q['db']}__{q['id']}.json").write_text(json.dumps(q), encoding="utf-8")
    questions.cmd_questions(SimpleNamespace(triaged=False, all=True))
    assert capsys.readouterr().out.strip() == OLDER_ALL
    questions.cmd_questions(SimpleNamespace(triaged=True, all=False))
    assert capsys.readouterr().out.strip() == OLDER_TRIAGED
