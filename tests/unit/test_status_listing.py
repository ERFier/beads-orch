"""`orch status` lists a ticket that carries both needs-human and human-task once (beads-orch-kt6r)."""

from __future__ import annotations

from pathlib import Path

import pytest

from beads_orch import cli, schedule
from beads_orch import loop as loop_mod
from beads_orch.app import readmodel
from beads_orch.config import C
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
    monkeypatch.setattr(cli, "load_state", lambda: {})
    monkeypatch.setattr(cli, "q_all", lambda: [])
    monkeypatch.setattr(cli, "_inflight_lines", lambda *a: [])
    monkeypatch.setattr(cli, "_pipeline_lines", lambda *a: [])
    monkeypatch.setattr(cli, "_job_lines", lambda s: ([], set()))
    monkeypatch.setattr(loop_mod, "read_ready", lambda: {})
    monkeypatch.setattr(loop_mod, "_orphaned_in_progress", lambda **kw: [])
    monkeypatch.setattr(loop_mod, "_claimed_in_progress", lambda o: [])
    monkeypatch.setattr(cli, "_activity_lines", lambda now: [])
    monkeypatch.setattr(cli, "_refusal_line", lambda: None)
    monkeypatch.setattr(cli, "_merge_refusal_line", lambda: None)
    monkeypatch.setattr(cli, "_changes_lines", lambda m: [])
    monkeypatch.setattr(schedule, "settings_path", lambda: Path("/nonexistent/schedule.json"))
    monkeypatch.setattr(schedule, "load", lambda path: None)
    monkeypatch.setattr(C, "tools", {}, raising=False)

    cli.cmd_status(None)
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
    from beads_orch import pipeline, slots

    monkeypatch.setattr(C, "pipelines", {"app": {"max_changes": limit}}, raising=False)
    monkeypatch.setattr(C, "general", {"wip_limit": 2}, raising=False)
    monkeypatch.setattr(pipeline, "pipeline_repos", lambda: ["app"])
    monkeypatch.setattr(slots, "open_issues", lambda db: [])
    monkeypatch.setattr(C, "repos", {"app": {}}, raising=False)
    monkeypatch.setattr(readmodel, "all_dbs", lambda: ["app"])
    monkeypatch.setattr(readmodel, "open_issues", lambda db: [])
    monkeypatch.setattr(readmodel, "runs", lambda s: {})
    monkeypatch.setattr(loop_mod, "read_ready", lambda: {})
    monkeypatch.setattr(loop_mod, "dispatchable", lambda *a, **kw: [])
    return cli._pipeline_lines(readmodel.build(state, Need.NONE))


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
    from beads_orch import pipeline, slots

    monkeypatch.setattr(
        C, "pipelines", {"app": {"steps": ["plan"], "max_changes": 3}}, raising=False
    )
    monkeypatch.setattr(pipeline, "pipeline_repos", lambda: ["app"])
    monkeypatch.setattr(slots, "open_issues", lambda db: [])
    monkeypatch.setattr(pipeline, "next_batch", lambda s, db, run, live: (None, ["none"]))
    state = {
        "pipeline": {"app": {"v": 1, "in_flight": [CHANGE_X]}},
        "specs": {
            "app:bug-batch/gate-output": {"format": "bugs", "epic": "app-3", "tickets": {}},
            "app:replan/r-7": {"format": "replan", "epic": "app-8"},
            "app:bug-batch/docs-fixes": BUGS_WAIT,
        },
    }
    lines = cli._pl_table(state, "app", True)
    assert (
        "In flight (3 of 3): x (plan app-9), bugs-gate-output (bug batch), replan-r-7 (mini change)"
    ) in lines
    assert "Waiting for a slot: bugs-docs-fixes" in lines
    doc = cli._pl_json(state, "app", True)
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
