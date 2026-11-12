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
    monkeypatch.setattr(status, "_job_snapshot", lambda s: {"rows": [], "waiting": []})
    monkeypatch.setattr(status, "_job_lines", lambda *a: ([], set()))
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


def _parked_state(monkeypatch, tmp_path, parked_at):
    """Two counted jobs, a parked ticket job, a parked merge, a parked ticketless start and a
    start refused for memory (parked too); the pool.json rows name the pool job of each."""
    import json

    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    rows = [
        {"label": "t-3: attempt", "work": "attempt gate", "reason": "max_gates 0 reached"},
        {"label": "app: merge", "work": "merge gate", "reason": "max_gates 0 reached"},
        {
            "label": "t-5: attempt",
            "work": "attempt",
            "reason": "memory: need 100 MB, free 50 MB above reserve 512 MB",
        },
    ]
    pool_rows = [
        r | {"mem_mb": 100, "cores": 1.5, "job": job, "parked": True, "parked_since": parked_at}
        for r, job in zip(rows, ("3-1", "3-2", "3-3"), strict=True)
    ]
    (tmp_path / "pool.json").write_text(json.dumps(pool_rows))
    runs = {
        "1-1": {"kind": "ticket", "db": "app", "tid": "t-1", "started": parked_at},
        "1-2": {"kind": "ticket", "db": "app", "tid": "t-2", "started": parked_at},
        "3-1": {"kind": "ticket", "db": "app", "tid": "t-3", "started": parked_at},
        "3-2": {"kind": "merge", "db": "app", "merging": "t-4", "started": parked_at},
        "3-3": {"kind": "ticket", "db": "app", "tid": None, "started": parked_at},
    }
    return {"runs": runs}


def test_parked_jobs_are_marked_and_counted(monkeypatch, tmp_path):
    """Two counted jobs and three parked ones of three kinds: counts and marks follow the job."""
    from datetime import datetime

    parked_at = "2026-11-09T19:50:00Z"
    s = _parked_state(monkeypatch, tmp_path, parked_at)
    since = f"{datetime.fromisoformat(parked_at).astimezone():%H:%M}"

    assert status._job_counts(status._job_snapshot(s)) == (2, 3)
    assert status._jobs_heading(SimpleNamespace(max_parallel=4, max_gates=2), 2, 3) == (
        "Jobs (2 of max_parallel 4 counted, 3 parked; max_gates 2):"
    )
    assert status._jobs_heading(SimpleNamespace(max_parallel=4, max_gates=2), 2, 0) == (
        "Jobs (2 of max_parallel 4 counted, 0 parked; max_gates 2):"
    )
    lines, _ = status._job_lines(s, status._job_snapshot(s))
    marked = [x for x in lines if "parked:" in x]
    assert len(marked) == 3
    (ticket,) = [x for x in marked if x.startswith("  3-1 ")]
    assert ticket.endswith(f", parked: waiting for attempt gate capacity since {since}")
    (merge,) = [x for x in marked if x.startswith("  3-2 ")]
    assert merge.endswith(f", merging t-4, parked: waiting for merge gate capacity since {since}")
    (ticketless,) = [x for x in marked if x.startswith("  3-3 ")]
    assert ticketless.endswith(
        f", parked: memory: need 100 MB, free 50 MB above reserve 512 MB since {since}"
    )
    assert not [x for x in lines if x.startswith("  1-") and "parked" in x]


def _status_env(monkeypatch, s):
    """cmd_status with the given job state and every other section stubbed out."""
    monkeypatch.setattr(status, "load_state", lambda: s)
    real_active = schedule.Active
    monkeypatch.setattr(schedule, "Active", lambda: real_active(max_parallel=4, max_gates=2))
    monkeypatch.setattr(readmodel, "build", lambda *a, **kw: project(Facts((), Need.CLOSED)))
    monkeypatch.setattr(status, "_question_dicts", lambda: [])
    monkeypatch.setattr("beads_orch.app.loop.recovery._orphaned_in_progress", lambda **kw: [])
    monkeypatch.setattr("beads_orch.app.loop.recovery._claimed_in_progress", lambda o: [])
    monkeypatch.setattr(status, "_inflight_lines", lambda *a: [])
    monkeypatch.setattr(status, "_pipeline_lines", lambda *a: [])
    monkeypatch.setattr(status, "_activity_lines", lambda now: [])
    monkeypatch.setattr(status, "_refusal_line", lambda: None)
    monkeypatch.setattr(status, "_merge_refusal_line", lambda: None)
    monkeypatch.setattr(status, "_changes_lines", lambda m: [])
    monkeypatch.setattr(schedule, "settings_path", lambda: Path("/nonexistent/schedule.json"))
    monkeypatch.setattr(schedule, "load", lambda path: None)
    monkeypatch.setattr(C, "tools", {}, raising=False)


def test_status_prints_the_counts_heading_with_and_without_parked_jobs(
    monkeypatch, tmp_path, capsys
):
    parked_at = "2026-11-09T19:50:00Z"
    s = _parked_state(monkeypatch, tmp_path, parked_at)
    _status_env(monkeypatch, s)

    status.cmd_status(None)
    out = capsys.readouterr().out
    assert "Jobs (2 of max_parallel 4 counted, 3 parked; max_gates 2):" in out

    (tmp_path / "pool.json").write_text("[]")
    status.cmd_status(None)
    out = capsys.readouterr().out
    assert "Jobs (5 of max_parallel 4 counted, 0 parked; max_gates 2):" in out
    assert "parked:" not in out


def test_status_reads_pool_json_once_so_heading_and_marks_agree(monkeypatch, tmp_path, capsys):
    """A job that resumes while status runs must not split the heading from the job lines."""
    from beads_orch.app import pool

    parked_at = "2026-11-09T19:50:00Z"
    s = _parked_state(monkeypatch, tmp_path, parked_at)
    _status_env(monkeypatch, s)
    real_read = pool.read_waiting
    reads = []

    def resumed_between_reads(path):
        reads.append(path)
        rows = real_read(path)
        (tmp_path / "pool.json").write_text("[]")  # the parked jobs get their slots now
        return rows

    monkeypatch.setattr(pool, "read_waiting", resumed_between_reads)
    status.cmd_status(None)
    text = capsys.readouterr().out

    assert len(reads) == 1
    assert "Jobs (2 of max_parallel 4 counted, 3 parked; max_gates 2):" in text
    assert sum("parked: " in x for x in text.splitlines()) == 3
    assert "Waiting:" in text


@pytest.mark.parametrize(
    "extra",
    [
        pytest.param({}, id="older-orch-rows-without-job-or-parked"),
        pytest.param({"job": 7, "parked": "yes", "parked_since": 5}, id="malformed-types"),
        pytest.param({"job": "", "parked": True}, id="empty-job"),
    ],
)
def test_rows_that_are_not_valid_parked_rows_count_as_not_parked(monkeypatch, tmp_path, extra):
    import json

    row = {"label": "t-1: attempt gate", "work": "attempt gate", "reason": "max_gates 1 reached"}
    (tmp_path / "pool.json").write_text(json.dumps([row | extra]))
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    s = {
        "runs": {
            "7": {"kind": "ticket", "db": "app", "tid": "t-1", "started": "2026-11-09T19:50:00Z"}
        }
    }

    snap = status._job_snapshot(s)
    assert status._job_counts(snap) == (1, 0)
    lines, _ = status._job_lines(s, snap)
    assert not [x for x in lines if "parked" in x]


@pytest.mark.parametrize(
    "since",
    [
        pytest.param(None, id="missing"),
        "yesterday-ish",
        pytest.param("0001-01-01T00:00:00+23:59", id="boundary"),
    ],
)
def test_parked_job_without_a_readable_since_shows_a_question_mark(
    monkeypatch, tmp_path, capsys, since
):
    import json

    row = {
        "label": "t-1: attempt gate",
        "work": "attempt gate",
        "reason": "max_gates 1 reached",
        "job": "7",
        "parked": True,
    }
    if since is not None:
        row["parked_since"] = since
    (tmp_path / "pool.json").write_text(json.dumps([row]))
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    s = {
        "runs": {
            "7": {"kind": "ticket", "db": "app", "tid": "t-1", "started": "2026-11-09T19:50:00Z"}
        }
    }
    snap = status._job_snapshot(s)
    lines, _ = status._job_lines(s, snap)
    assert [x for x in lines if "parked:" in x][0].endswith("since ?")

    monkeypatch.setattr(status, "load_state", lambda: s)
    monkeypatch.setattr(
        status, "_schedule_limits", lambda: SimpleNamespace(max_parallel=4, max_gates=2)
    )
    status.cmd_status(SimpleNamespace(json=True))
    job = json.loads(capsys.readouterr().out)["jobs"][0]
    assert job["parked"] is True and job["parked_since"] is None


ACTIVE_SCHEDULE = """\
[schedule]
timezone = "UTC"
default_profile = "busy"

[profiles.busy]
max_parallel = 4
max_gates = 2
"""


def _schedule_file(monkeypatch, tmp_path, text):
    """The machine settings file of the run: absent when text is None."""
    path = tmp_path / "machine.toml"
    if text is not None:
        path.write_text(text)
    monkeypatch.setattr(schedule, "settings_path", lambda: path)


def test_status_json_flags_each_job_parked_or_not(monkeypatch, tmp_path, capsys):
    """`orch status --json` prints the counts and every job with its fields and parked flag."""
    import json
    from datetime import datetime

    from beads_orch.app.cli import parser

    parked_at = "2026-11-09T19:50:00Z"
    s = _parked_state(monkeypatch, tmp_path, parked_at)
    monkeypatch.setattr(status, "load_state", lambda: s)
    _schedule_file(monkeypatch, tmp_path, ACTIVE_SCHEDULE)
    args = parser.build_parser().parse_args(["status", "--json"])
    args.f(args)
    doc = json.loads(capsys.readouterr().out)
    assert (doc["max_parallel"], doc["max_gates"], doc["counted"], doc["parked"]) == (4, 2, 2, 3)
    jobs = {j["id"]: j for j in doc["jobs"]}
    assert set(jobs) == {"1-1", "1-2", "3-1", "3-2", "3-3"}
    keys = {
        "id",
        "kind",
        "db",
        "tid",
        "merging",
        "started",
        "parked",
        "parked_wait",
        "parked_since",
    }
    assert all(set(j) == keys for j in doc["jobs"])
    assert all(isinstance(j["parked"], bool) for j in doc["jobs"])
    assert [jobs[k]["parked"] for k in ("1-1", "1-2")] == [False, False]
    assert all(jobs[k]["parked"] for k in ("3-1", "3-2", "3-3"))
    assert (jobs["1-1"]["kind"], jobs["1-1"]["db"], jobs["1-1"]["tid"]) == ("ticket", "app", "t-1")
    assert jobs["1-1"]["started"] == parked_at
    assert jobs["1-1"]["merging"] is None
    assert (jobs["3-2"]["kind"], jobs["3-2"]["db"], jobs["3-2"]["merging"]) == (
        "merge",
        "app",
        "t-4",
    )
    assert jobs["3-2"]["tid"] is None
    assert jobs["3-3"]["tid"] is None and jobs["3-3"]["kind"] == "ticket"
    assert jobs["3-1"]["parked_wait"] == "waiting for attempt gate capacity"
    assert jobs["1-1"]["parked_wait"] is None and jobs["1-1"]["parked_since"] is None
    assert jobs["3-1"]["parked_since"] == datetime.fromisoformat(parked_at).isoformat()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(ACTIVE_SCHEDULE, (4, 2), id="active-profile"),
        pytest.param(None, (1, 1), id="unset-schedule"),
        pytest.param("[schedule\n", (1, 1), id="broken-schedule"),
    ],
)
def test_status_json_limits_come_from_the_active_schedule(
    monkeypatch, tmp_path, capsys, text, expected
):
    import json

    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(status, "load_state", lambda: {"runs": {}})
    _schedule_file(monkeypatch, tmp_path, text)
    status.cmd_status(SimpleNamespace(json=True))
    doc = json.loads(capsys.readouterr().out)
    assert (doc["max_parallel"], doc["max_gates"]) == expected
    assert doc["jobs"] == [] and doc["counted"] == 0 and doc["parked"] == 0
