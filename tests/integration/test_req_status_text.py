"""REQ-110 (b)-(d) and REQ-108 (b)/(c) for `orch status`: printable lines, read-only, no traceback."""

from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from datetime import UTC, datetime, timedelta

import pytest

from beads_orch.app import pool
from beads_orch.app.cli import main
from beads_orch.app.loop import common as loop
from beads_orch.app.loop import jobs
from beads_orch.platform import schedule
from beads_orch.platform.config import C
from beads_orch.store import state

pytestmark = pytest.mark.component("ops")

REPO = "csaf-toolkit"
BAD = re.compile(r"[\x00-\x09\x0b-\x1f\x7f]")


@pytest.fixture
def ws(workspace, monkeypatch, tmp_path):
    w = workspace()
    w.log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(w.log))
    return w


def _ticket(ws, labels="", title="T"):
    return ws.bd(REPO, "create", title, "-t", "task", "-l", labels)["id"]


def _state_file(ws):
    return ws.sys / ".orchestra" / "state.json"


def _state(ws, **sections):
    f = _state_file(ws)
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps(sections), encoding="utf-8")
    return f


def _question(ws, qid, **fields):
    d = ws.sys / ".orchestra" / "questions"
    d.mkdir(parents=True, exist_ok=True)
    q = {"id": qid, "db": REPO} | fields
    (d / f"{REPO}__{qid}.json").write_text(json.dumps(q), encoding="utf-8")


def _status(ws, check=True):
    return ws.orch("status", check=check)


def _assert_clean(out):
    assert not BAD.search(out), repr(out)
    assert "\x1b" not in out and "\x07" not in out


def test_req110_question_and_review_entries_are_printable_lines(ws):
    t = _ticket(ws, "awaiting-review", title="Work")
    review = _ticket(ws, title="Rev \x1b]0;pwned\x07 title")
    qid = _ticket(ws)
    _state(ws, reviews={f"{REPO}:{review}": t})
    _question(
        ws,
        qid,
        blocks="b-1\x1b[2J\rsecond\nthird",
        answerer="human",
        question="Which\x1b[2J?\r\nsecond line",
    )
    out = _status(ws)
    _assert_clean(out)
    assert "second line" not in out and "third" not in out
    entry = [x for x in out.splitlines() if qid in x]
    assert len(entry) == 1
    assert entry[0] == f"     b-1?[2J: {qid} (human) Which?[2J?"
    assert f"{t} → review {review}" in out


def test_req110_question_with_long_control_text_is_cut(ws):
    qid = _ticket(ws)
    _question(ws, qid, blocks="t-1", answerer="human", question="\x1b[2J" + "a" * 200)
    out = _status(ws)
    _assert_clean(out)
    line = next(x for x in out.splitlines() if qid in x)
    assert line.endswith("?[2J" + "a" * 76)


def test_req110_review_ticket_title_is_not_echoed_raw(ws):
    t = _ticket(ws, "awaiting-review")
    review = _ticket(ws, "needs-human", title="\x1b]0;pwned\x07review")
    _state(ws, reviews={f"{REPO}:{review}": t})
    out = _status(ws)
    _assert_clean(out)
    lines = [x for x in out.splitlines() if x.startswith(f"   {review}:")]
    assert lines == [f"   {review}: ?]0;pwned?review"]


def test_req110_d_needs_human_title_is_one_printable_line(ws):
    title = "\x1b]0;pwned\x07 head\nsecond"
    t = _ticket(ws, "needs-human", title=title)
    h = _ticket(ws, "human-task", title=title)
    out = _status(ws)
    _assert_clean(out)
    assert "second" not in out
    for tid in (t, h):
        lines = [x for x in out.splitlines() if x.startswith(f"   {tid}:")]
        assert len(lines) == 1
        assert lines[0] == f"   {tid}: ?]0;pwned? head"


def _digest(ws):
    f = _state_file(ws)
    return hashlib.sha256(f.read_bytes()).hexdigest()


def _bd_argv(ws):
    if not ws.log.exists():
        return []
    return [json.loads(x)["argv"] for x in ws.log.read_text().splitlines() if x.strip()]


def test_req108_b_status_is_read_only(ws):
    t = _ticket(ws, "awaiting-review")
    r = _ticket(ws, "ready-to-merge")
    qid = _ticket(ws)
    stuck = _ticket(ws, "needs-human")
    _state(
        ws,
        reviews={f"{REPO}:{r}": t},
        expedited=[{"db": REPO, "kind": "ticket", "id": t, "since": "2026-10-17T10:00:00"}],
        running={"db": REPO, "tid": t, "pid": 1, "started": "2026-10-17T10:00:00"},
    )
    _question(ws, qid, blocks=stuck, answerer="human", question="Which?")
    before = _digest(ws)
    ws.log.write_text("")
    out = _status(ws)
    assert stuck in out
    assert _digest(ws) == before
    argv = _bd_argv(ws)
    assert argv, "status should read from bd"
    reads = {"list", "show", "ready", "children", "memories", "search", "dep"}
    assert all(a[0] in reads for a in argv), argv


@pytest.mark.parametrize(
    "marks",
    ["x", [1, {}, {"db": "a"}], None, 5, {"db": REPO}, [None, "x", [], {"id": 3, "db": 4}]],
    ids=["str", "mixed-list", "none", "int", "dict", "junk-list"],
)
def test_req108_c_status_survives_malformed_expedited(ws, marks):
    _ticket(ws, "needs-human")
    _state(ws, expedited=marks)
    before = _digest(ws)
    out = _status(ws, check=False)
    assert "Traceback" not in out
    assert "needs-human" in out or "== " + REPO in out
    assert _digest(ws) == before
    assert ws.orch("status", check=False) == out


def _future(hours):
    return (datetime.now(UTC) + timedelta(hours=hours)).isoformat()


def _local(iso):
    return f"{datetime.fromisoformat(iso).astimezone():%Y-%m-%d %H:%M} (local)"


def test_status_manual_pauses_and_dispatch_hold(ws):
    until = _future(2)
    _state(
        ws,
        paused={
            "claude": {
                "cls": "manual",
                "until": None,
                "by": "alice",
                "since": "2026-10-21T08:00:00Z",
                "detail": "",
            },
            "codex": {
                "cls": "manual",
                "until": until,
                "by": "bob",
                "since": "2026-10-21T09:00:00Z",
                "detail": "rate\x1b[2J limits",
            },
        },
        dispatch_pause={
            "by": "carol",
            "since": "2026-10-21T07:00:00Z",
            "until": None,
            "reason": "",
        },
    )
    out = _status(ws)
    _assert_clean(out)
    lines = out.splitlines()
    assert "  claude  manual  until orch unpause  set by alice since 2026-10-21T08:00:00Z" in lines
    i = lines.index(
        f"  codex  manual  until {_local(until)}  set by bob since 2026-10-21T09:00:00Z"
    )
    assert lines[i + 1] == "  rate[2J limits"
    hold = "Dispatch paused by carol since 2026-10-21T07:00:00Z until orch unpause"
    assert hold in lines
    if "Tools:" in lines:
        assert lines.index(hold) < lines.index("Tools:")
    _state(
        ws,
        dispatch_pause={
            "by": "x\x1b[2J",
            "since": "2026-10-21T07:00:00Z",
            "until": until,
            "reason": "why\x1b[2J",
        },
    )
    out = _status(ws)
    _assert_clean(out)
    assert (
        f"Dispatch paused by x?[2J since 2026-10-21T07:00:00Z until {_local(until)}: why[2J" in out
    )


def _c_star(out):
    return sorted({c for c in out.replace("\n", "") if unicodedata.category(c).startswith("C")})


def test_req190_a_hand_edited_state_fields_are_clean_and_cut_in_every_command(ws):
    t = _ticket(ws, "ready-to-merge", title="Ready")
    until = _future(2)
    evil_by = "x\x1b[2J"
    evil_since = "S\r" * 50
    evil_reason = "a\x1b]52;c;Zm9v\x07b‮c"
    _state(
        ws,
        paused={
            "claude": {
                "cls": "manual\nFAKE",
                "until": until,
                "by": evil_by,
                "since": evil_since,
                "detail": evil_reason,
            },
            "codex": {
                "cls": "manual",
                "until": None,
                "by": evil_by + "B" * 100,
                "since": evil_since,
                "detail": evil_reason + "R" * 300,
            },
        },
        dispatch_pause={
            "by": evil_by + "D" * 100,
            "since": "2026-10-21T07:00:00Z",
            "until": until,
            "reason": evil_reason + "R" * 300,
        },
        approvals={f"{REPO}:{t}": {"by": evil_by + "A" * 100, "at": evil_since, "tip": "a" * 40}},
    )
    shown = {"status": _status(ws), "pending": ws.orch("pending")}
    for name, out in shown.items():
        assert not _c_star(out), (name, repr(out))
    status, pending = shown["status"], shown["pending"]
    assert not [x for x in status.splitlines() if x.startswith("FAKE")]
    assert "  claude  manual  until " in status  # `cls` stops at its first line
    by_line = next(x for x in status.splitlines() if "  codex  manual  until orch unpause" in x)
    by, since = by_line.split("set by ")[1].split(" since ")
    assert by == ("x?[2J" + "B" * 100)[:64]
    assert since == "S"  # a hand-edited `since` is one line cut to 32
    reasons = [x for x in status.splitlines() if x.startswith("  a]52;c;Zm9v")]
    assert [len(x) - 2 for x in reasons] == [200]
    hold = next(x for x in status.splitlines() if x.startswith("Dispatch paused by"))
    assert hold.startswith("Dispatch paused by " + ("x?[2J" + "D" * 100)[:64] + " since ")
    assert len(hold.split(": ", 1)[1]) == 200
    approved = next(x for x in pending.splitlines() if "approved by" in x)
    assert approved.strip().startswith("approved by " + ("x?[2J" + "A" * 100)[:64] + " at S (tip ")
    # the loop's log line (`orch run`) and `orch unpause` print the same fields
    out = ws.orch("run", "--once")
    assert not _c_star(out), repr(out)
    line = next(x for x in out.splitlines() if "dispatch paused by" in x)
    assert f"by {('x?[2J' + 'D' * 100)[:64]} until " in line
    assert len(line.split(": ", 1)[1]) == 200
    out = ws.orch("unpause")
    assert not _c_star(out), repr(out)
    assert f"unpaused codex (manual, set by {('x?[2J' + 'B' * 100)[:64]})" in out
    assert f"dispatch resumed (set by {('x?[2J' + 'D' * 100)[:64]})" in out


_TRIAGED = {
    "answerer": "opus",
    "triage_role": "architect",
    "answered_by": "architect",
    "answered_at": "2026-10-25 10:00",
}


@pytest.mark.parametrize(
    "case",
    [
        "Status after a triaged answer",
        "Status while triage runs",
        "Ticket closed",
        "No triaged answers",
    ],
)
def test_req217_status_lists_answers_given_without_the_human(ws, case):
    t = _ticket(ws, "needs-human")
    qid = _ticket(ws)
    if case == "Status after a triaged answer":
        _question(
            ws, qid, blocks=t, question="Which?\x1b[2J\nsecond", answer="Use A\x07", **_TRIAGED
        )
    elif case == "Status while triage runs":
        _question(ws, qid, blocks=t, question="Which?", answerer="opus", triage_role="architect")
    elif case == "Ticket closed":
        _question(ws, qid, blocks=t, question="Which?", answer="Use A", **_TRIAGED)
        ws.bd(REPO, "close", t)
    else:
        _question(ws, qid, blocks=t, question="Which?", answerer="opus")
    out = _status(ws)
    _assert_clean(out)
    tri = ws.orch("questions", "--triaged")
    if case == "Ticket closed":
        assert qid in tri
        _assert_clean(tri)
    elif case == "No triaged answers":
        assert tri.strip() == "No triaged questions."
    if case == "Status after a triaged answer":
        assert "   Answered without you:" in out
        assert f"     {t}: {qid} (architect) Which??[2J → Use A?" in out.splitlines()
        assert "second" not in out
    elif case == "Status while triage runs":
        assert f"     {t}: {qid} (opus, answer agent, asked for human) Which?" in out.splitlines()
        assert "(human, asked for human)" not in out
        assert "Answered without you" not in out
    else:
        assert "Answered without you" not in out


@pytest.mark.req("REQ-281")
@pytest.mark.parametrize("case", ["cleared", "escalated", "open"])
def test_req281_b_status_after_a_cleared_stop(ws, case):
    t = _ticket(ws, "needs-human")
    qid = _ticket(ws)
    stop = {
        "stop": "attempts",
        "question": "Stop?",
        "context": "ctx\x1b[31m red\rback",
        "asked_for": "human",
    }
    if case == "cleared":
        _question(ws, qid, blocks=t, answer="Go on", **stop, **_TRIAGED)
    elif case == "escalated":
        _question(
            ws,
            qid,
            blocks=t,
            **stop,
            **(_TRIAGED | {"answered_by": "orch", "answer": "escalated to the human: too big"}),
        )
    else:
        _question(ws, qid, blocks=t, answerer="opus", triage_role="architect", **stop)
    out = _status(ws)
    tri = ws.orch("questions", "--triaged")
    for text in (out, tri):
        _assert_clean(text)
        assert "\r" not in text
    if case == "open":
        assert f"     {t}: {qid} (opus, answer agent, asked for human) Stop?" in out.splitlines()
        assert "Answered without you" not in out
        assert qid not in tri
        return
    assert "   Answered without you:" in out
    assert any(x.startswith(f"     {t}: {qid} ") for x in out.splitlines())
    assert qid in tri
    if case == "escalated":
        assert "escalated to the human: too big" in tri
    assert "ctx?[31m red?back" in tri or "\x1b" not in tri


def test_req217_questions_triaged_lists_newest_first(ws):
    t = _ticket(ws)
    _question(ws, "q-old", blocks=t, question="Old?\x1b[2J", answer="A1", **_TRIAGED)
    _question(
        ws,
        "q-new",
        blocks=t,
        question="New?",
        answer="A2",
        reused_from="q-old",
        answerer="human",
        answered_by="orch",
        answered_at="2026-10-25 11:00",
    )
    for n in ("q-tie-a", "q-tie-b"):  # same minute: the later asked_at comes first
        _question(
            ws,
            n,
            blocks=t,
            question=n,
            answer="A",
            reused_from="q-old",
            answered_by="orch",
            answered_at="2026-10-25 09:00",
            asked_at="2026-10-25 08:5" + ("1" if n == "q-tie-a" else "2"),
        )
    _question(ws, "q-human", blocks=t, question="H?", answer="X", answered_by="human")
    out = ws.orch("questions", "--triaged")
    _assert_clean(out)
    assert out.index("q-new") < out.index("q-old")
    assert "q-human" not in out
    assert out.index("q-tie-b") < out.index("q-tie-a")
    assert "  Answer (orch, 2026-10-25 11:00): A2" in out
    assert "  Answer (architect, 2026-10-25 10:00): A1" in out


_OFFICE = (
    '[schedule]\ntimezone = "Europe/Berlin"\n'
    '[schedule.windows.office]\ndays = ["mon", "tue", "wed", "thu", "fri"]\n'
    'from = "08:00"\nto = "18:00"\nprofile = "office"\n'
    '[profiles.office]\nhold = ["merges", "pipeline"]\ngate_workers = 2\nnice = 10\n'
)


def _machine(monkeypatch, tmp_path, text):
    path = tmp_path / "machine.toml"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(path))
    return path


def test_req262_status_inside_a_window(ws, monkeypatch, tmp_path, capsys):
    from zoneinfo import ZoneInfo

    _machine(monkeypatch, tmp_path, _OFFICE)
    monday = datetime(2026, 10, 26, 10, 0, tzinfo=ZoneInfo("Europe/Berlin"))
    monkeypatch.setattr(schedule, "now", lambda: monday)
    # in this process: the injected clock does not reach a spawned `orch status`
    saved = dict(C.__dict__)
    try:
        main.main(["--config", str(ws.sys / "orch.toml"), "status"])
    finally:
        C.__dict__.clear()
        C.__dict__.update(saved)
    out = capsys.readouterr().out
    assert "Schedule (" in out and "Europe/Berlin" in out
    assert "now: office (profile office: hold merges, pipeline" in out
    assert "next: Mon 18:00" in out
    assert "merges held by schedule" in out
    _assert_clean(out)


def test_req262_status_none_and_invalid(ws, monkeypatch, tmp_path):
    path = _machine(monkeypatch, tmp_path, None)
    assert f"Schedule: none ({path} not found)" in _status(ws)
    path.write_text(_OFFICE.replace("nice = 10", "nice = 25"), encoding="utf-8")
    out = _status(ws)
    assert "Schedule: invalid (" in out and "nice" in out


def test_req262_status_key_with_escape(ws, monkeypatch, tmp_path):
    _machine(monkeypatch, tmp_path, _OFFICE + '"bad\\u001b[31mkey" = 1\n')
    out = _status(ws)
    assert "Schedule: invalid (" in out
    _assert_clean(out)


def _pool(ws, rows):
    f = ws.sys / ".orchestra" / "pool.json"
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps(rows), encoding="utf-8")


def _activity(ws, phases, *, pid=None):
    f = ws.sys / ".orchestra" / "activity.json"
    f.parent.mkdir(exist_ok=True)
    f.write_text(
        json.dumps({"v": 1, "pid": os.getpid() if pid is None else pid, "phases": phases}),
        encoding="utf-8",
    )
    return f


def test_req299_activity_block(ws):
    since = datetime.fromisoformat("2026-10-28T09:15:00+00:00")
    hhmm = since.astimezone().strftime("%H:%M")
    expected_end = (since + timedelta(seconds=720)).astimezone().strftime("%H:%M")
    _activity(
        ws,
        [
            {
                "subject": "pipeline app",
                "what": "release",
                "depth": 0,
                "since": since.isoformat(),
                "expect_s": None,
            },
            {
                "subject": "pipeline app",
                "what": "release: release gate and changelog on chore/release-0.19.0",
                "depth": 1,
                "since": since.isoformat(),
                "expect_s": 720,
            },
            {
                "subject": "bad\x1b[31m\nsubject",
                "what": "step",
                "depth": 0,
                "since": since.isoformat(),
                "expect_s": "bad",
            },
        ],
    )
    out = _status(ws)
    _assert_clean(out)
    assert f"Activity:\n  pipeline app: release since {hhmm} (" in out
    assert (
        "    pipeline app: release: release gate and changelog on chore/release-0.19.0 "
        f"since {hhmm} ("
    ) in out
    assert f", usually 12m00s, expected end {expected_end}" in out
    assert f"  bad?[31m: step since {hhmm} (" in out


@pytest.mark.parametrize("source", ["dead-pid", "missing", "empty-phases"])
def test_req299_no_activity(ws, source):
    baseline = _status(ws)
    f = ws.sys / ".orchestra" / "activity.json"
    if source == "dead-pid":
        _activity(
            ws,
            [
                {
                    "subject": "stale",
                    "what": "step",
                    "depth": 0,
                    "since": "2026-10-28T09:15:00+00:00",
                }
            ],
            pid=2**62,
        )
    elif source == "empty-phases":
        _activity(ws, [])
    else:
        f.unlink(missing_ok=True)
    out = _status(ws)
    assert "Activity:" not in out
    assert out == baseline


def test_req274_two_jobs_and_a_waiting_gate(ws):
    _state(
        ws,
        runs={
            "4711-3": {
                "kind": "ticket",
                "db": REPO,
                "tid": "app-12",
                "role": "implementer",
                "tool": "claude-opus",
                "started": "2026-10-27T09:12:00",
                "step": "agent run",
            },
            "4711-5": {
                "kind": "merge",
                "db": REPO,
                "branch": "develop",
                "started": "2026-10-27T09:20:00",
                "merging": "app-9",
            },
        },
    )
    _pool(
        ws,
        [
            {
                "label": "app-14",
                "work": "attempt gate",
                "reason": "max_gates 1 reached",
                "mem_mb": 1400,
                "cores": 9.6,
            }
        ],
    )
    lines = _status(ws).splitlines()
    assert "Jobs (2 of max_parallel 1 counted, 0 parked; max_gates 1):" in lines
    assert "  4711-3 ticket app-12 (implementer, claude-opus) since 09:12, agent run" in lines
    assert f"  4711-5 merge {REPO}/develop since 09:20, merging app-9" in lines
    assert "Waiting:" in lines
    assert "  app-14 attempt gate: max_gates 1 reached (est. 1400 MB, 9.6 cores)" in lines


def test_req274_no_job_runs(ws):
    _pool(ws, [{"label": "app-14", "work": "attempt gate", "reason": "max_gates 1 reached"}])
    out = _status(ws)
    assert "Jobs: none" in out.splitlines()
    assert "Waiting:" in out.splitlines()
    assert "  app-14 attempt gate: max_gates 1 reached" in out.splitlines()


def test_req274_status_lists_summary_and_pipeline_jobs(ws):
    _state(
        ws,
        runs={
            "summary-1": {
                "kind": "summary",
                "pid": 1,
                "started": "2026-10-27T09:12:00",
                "merging": None,
            },
            "pipeline-1": {
                "kind": "pipeline",
                "db": REPO,
                "pid": 2,
                "started": "2026-10-27T09:20:00",
                "merging": None,
            },
        },
    )
    lines = _status(ws).splitlines()
    assert "Jobs (1 of max_parallel 1 counted, 0 parked; max_gates 1):" in lines
    assert "  summary-1 summary ? since 09:12" in lines
    assert f"  pipeline-1 pipeline {REPO} since 09:20" in lines


@pytest.mark.parametrize(
    "kind,raises",
    [("summary", False), ("summary", True), ("pipeline", False), ("pipeline", True)],
)
def test_req274_loop_summary_and_pipeline_jobs_write_and_remove_run(ws, monkeypatch, kind, raises):
    runs = {}
    snapshots = []
    monkeypatch.setattr("beads_orch.app.loop.order.load_state", lambda: {"runs": runs})
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.load_state", lambda: {"runs": runs})
    monkeypatch.setattr("beads_orch.app.loop.merges.load_state", lambda: {"runs": runs})
    monkeypatch.setattr("beads_orch.app.loop.jobs.load_state", lambda: {"runs": runs})
    monkeypatch.setattr("beads_orch.app.loop.run.load_state", lambda: {"runs": runs})
    monkeypatch.setattr("beads_orch.app.loop.order.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.run.save_state", lambda s: None)

    def inspect(s, *args, **kwargs):
        snapshots.append(dict(state.runs(s)))
        if raises:
            raise RuntimeError("stub failure")

    job = pool.Job("job-1", kind, frozenset(), None, None, None)
    if kind == "summary":
        monkeypatch.setattr("beads_orch.app.loop.housekeeping._summarize_waiting", inspect)
        monkeypatch.setattr("beads_orch.app.loop.jobs._summarize_waiting", inspect)
        run = lambda: jobs._run_summary_job(lambda: False, lambda: None, False, job)
    else:
        monkeypatch.setattr(loop.pipeline, "tick_repo", inspect)
        run = lambda: jobs._run_pipeline_job(
            REPO, datetime.now(UTC), datetime.now(UTC), lambda: None, lambda: False, job
        )

    if raises:
        with pytest.raises(RuntimeError, match="stub failure"):
            run()
    else:
        run()
    assert snapshots and snapshots[0]["job-1"]["kind"] == kind
    entry = snapshots[0]["job-1"]
    assert entry.get("db") == (REPO if kind == "pipeline" else None)
    assert entry["pid"] == os.getpid()
    assert entry["started"]
    assert entry["merging"] is None
    assert "job-1" not in state.runs({"runs": runs})


def test_req274_no_raw_control_characters(ws):
    _state(
        ws,
        runs={
            "1-\x1b[31m1": {
                "kind": "ticket",
                "db": REPO,
                "tid": "t\x1b[2J",
                "tool": "to\x1bol",
                "started": "x\x1b",
            }
        },
    )
    _pool(ws, [{"label": "a", "work": "gate", "reason": "why\x1b[0m"}])
    out = _status(ws)
    assert "Jobs (" in out and "Waiting:" in out
    _assert_clean(out)


_SINCE = "2026-10-28T09:15:00+00:00"


def _row(**fields):
    return {"subject": "s", "what": "w", "depth": 0, "since": _SINCE, "expect_s": None} | fields


@pytest.mark.req("REQ-299")
@pytest.mark.parametrize(
    "row,shown",
    [
        (_row(subject="a\x1b[31m‮\x07", what="x\ry\x00"), "  a?[31m??: x since"),
        (_row(depth=-1), None),
        (_row(depth=True), None),
        (_row(depth="1"), None),
        (_row(depth=2.0), None),
        (_row(since=5), None),
        (_row(since="not a time"), None),
        (_row(since="2026-10-28T09:15:00"), None),
        (_row(since="2026-10-28T09:15:00+00:00\x1b[2J"), None),
        (_row(expect_s=float("inf")), ", no estimate"),
        (_row(expect_s=float("nan")), ", no estimate"),
        (_row(expect_s=1e300), ", no estimate"),
        (_row(expect_s=-1e300), ", no estimate"),
        (_row(expect_s=True), ", no estimate"),
        (_row(expect_s=[1]), ", no estimate"),
        (_row(subject=["x"], what={"a": 1}), "  ['x']: {'a': 1} since"),
        (_row(subject=None, what=None), ":  since 09:15"),
        (_row(depth=5000), "  " * 5001 + "s: w since"),
    ],
)
def test_req299_forged_row_is_printed_clean_or_skipped(ws, row, shown):
    _activity(ws, [row])
    out = _status(ws)
    _assert_clean(out)
    assert "‮" not in out
    if shown is None:
        assert "Activity:" not in out
    else:
        assert "Activity:" in out and shown in out
    assert "Traceback" not in out


@pytest.mark.req("REQ-299")
@pytest.mark.parametrize("forge", ["pid-str", "pid-bool", "pid-null", "v2", "huge", "symlink"])
def test_req299_forged_file_is_ignored(ws, forge, tmp_path):
    baseline = _status(ws)
    f = _activity(ws, [_row()])
    doc = json.loads(f.read_text(encoding="utf-8"))
    if forge == "pid-str":
        f.write_text(json.dumps(doc | {"pid": str(os.getpid())}), encoding="utf-8")
    elif forge == "pid-bool":
        f.write_text(json.dumps(doc | {"pid": True}), encoding="utf-8")
    elif forge == "pid-null":
        f.write_text(json.dumps(doc | {"pid": None}), encoding="utf-8")
    elif forge == "v2":
        f.write_text(json.dumps(doc | {"v": 2}), encoding="utf-8")
    elif forge == "huge":
        f.write_text("[" * 200_000, encoding="utf-8")
    else:
        elsewhere = tmp_path / "elsewhere.txt"
        elsewhere.write_text("not json", encoding="utf-8")
        f.unlink()
        f.symlink_to(elsewhere)
    out = _status(ws)
    assert out == baseline and "Activity:" not in out


@pytest.mark.req("REQ-299")
def test_req299_huge_depth_does_not_crash_status(ws):
    _activity(ws, [_row(depth=10**12)])
    out = _status(ws, check=False)
    assert "Traceback" not in out and "MemoryError" not in out
