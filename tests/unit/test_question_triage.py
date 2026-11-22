"""Unit tests for the question-triage helpers in state.py (REQ-213, REQ-215)."""

from __future__ import annotations

import json
import time

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app import questions as app_questions
from beads_orch.app.loop import housekeeping, order
from beads_orch.platform import util
from beads_orch.platform.config import C
from beads_orch.store import state as S
from beads_orch.store.questions import FileQuestions, question_from


@pytest.fixture
def qs(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "qdir", tmp_path / "questions", raising=False)
    monkeypatch.setattr(C, "roles", {}, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "repos", {"r": {}}, raising=False)
    monkeypatch.setattr(C, "system", "r", raising=False)
    calls = []
    monkeypatch.setattr(beads, "label_add", lambda db, t, lb, **k: calls.append(("add", db, t, lb)))
    monkeypatch.setattr(beads, "label_rm", lambda db, t, lb, **k: calls.append(("rm", db, t, lb)))
    logs = []
    monkeypatch.setattr(util, "log", logs.append)
    return calls, logs


def _save(q):
    """Write a question file in the layout of an older orch (REQ-636)."""
    C.qdir.mkdir(parents=True, exist_ok=True)
    (C.qdir / f"{q['db']}__{q['id']}.json").write_text(json.dumps(q), encoding="utf-8")


def _all():
    return [q.stored() for q in FileQuestions().questions()]


def _record(q):
    rec = question_from(q)
    assert rec is not None
    return rec


def _q(qid, text, answer=None, by="human", at="2026-10-25 10:00", **kw):
    q = {"id": qid, "db": "r", "blocks": "t-1", "question": text, "asked_at": at, "answer": answer}
    if answer:
        q.update(answered_by=by, answered_at=at)
    q.update(kw)
    _save(q)
    return q


def test_req215_normalise():
    assert S.normalise_question("  May  we\tedit A.py?! ") == S.normalise_question(
        "may we edit a.py"
    )


@pytest.mark.parametrize(
    ("scenario", "earlier", "asked", "expect"),
    [
        (
            "Same question asked again",
            {"question": "May this ticket also change tests/affected.py?", "by": "human"},
            "  may this  ticket also change TESTS/affected.py ",
            "q1",
        ),
        (
            "Second repeat",
            {"question": "Same?", "by": "human", "reused": True},
            "Same?",
            None,
        ),
        (
            "Similar but different question",
            {"question": "May I edit a.py?", "by": "human"},
            "May I edit b.py?",
            None,
        ),
        (
            "Earlier answer from orch",
            {"question": "Same?", "by": "orch"},
            "Same?",
            None,
        ),
    ],
)
def test_req215_reusable_answer(qs, scenario, earlier, asked, expect):
    _q("q1", earlier["question"], answer="A) yes", by=earlier["by"])
    if earlier.get("reused"):
        _q("q2", earlier["question"], answer="same as q1", by="orch", reused_from="q1")
    found = app_questions.router().reusable("r", "t-1", asked)
    assert (found.id if found else None) == expect, scenario


def test_req215_reusable_answer_newest_and_scoped(qs):
    _q("q1", "Same?", answer="old", at="2026-10-25 09:00")
    _q("q2", "Same?", answer="new", at="2026-10-25 11:00")
    _q("q3", "Same?", answer="other ticket", at="2026-10-25 12:00", blocks="t-2")
    _q("q4", "Same?")
    router = app_questions.router()
    assert router.reusable("r", "t-1", "Same?").id == "q2"
    assert router.reusable("other", "t-1", "Same?") is None


def test_req213_triage_question(qs):
    calls, logs = qs
    q = _q("q9", "No pip?", answerer="human", notify_deferred=True, triage_role="answer-opus")
    app_questions.router().release([_record(q)])
    assert calls == [("rm", "r", "q9", "answer:human"), ("add", "r", "q9", "role:answer-opus")]
    saved = FileQuestions().find("q9").stored()
    assert saved["answerer"] == "opus"
    assert saved["triage_role"] == "answer-opus"
    assert saved["notify_deferred"] is False
    assert logs == ["q9: question for the human on t-1 triaged to answer-opus"]


def test_req213_q_format_asked_for():
    q = {"id": "q1", "db": "r", "blocks": "t-1", "question": "Why?"}
    assert "Asked for" not in S.q_format(q)
    q["triage_role"] = "answer-opus"
    assert "  Asked for: human (triaged to answer-opus)" in S.q_format(q).splitlines()


def test_req280_q_format_before_needs_human_line():
    q = {"id": "q1", "db": "r", "blocks": "t-1", "question": "Why?"}
    for stop in ("attempts", "review-rounds"):
        q["stop"] = stop
        assert f"  Before needs-human: {stop} limit on t-1" in S.q_format(q).splitlines()
    for stop in ("other", None):
        q.pop("stop", None) if stop is None else q.update(stop=stop)
        assert not any("Before needs-human" in line for line in S.q_format(q).splitlines())


_EVIL = "Q\x1b[31mred\x1b[0m\rovr\nsecond line"


def _evil_question():
    return _q(
        "q7",
        _EVIL,
        context=_EVIL,
        suggest=_EVIL,
        options={"A": _EVIL, "B\x1b": "ok"},
        answerer="human",
    )


def _assert_clean(out):
    assert "\x1b" not in out
    assert "\r" not in out
    assert "\n    second line" in out  # kept, as an indented continuation
    assert out.splitlines()[0].startswith("[q7] (r, blocks t-1) Q?[31mred")


def test_q_display_cleans_every_free_text_field(qs):
    out = S.q_display(_evil_question())
    _assert_clean(out)
    assert "  A) Q?[31mred" in out
    # question, context, option A and suggested each add a continuation line
    assert len(out.splitlines()) == 9
    assert all(
        x.startswith("  ")
        for x in out.splitlines()[1:]
        if "second line" in x or x.startswith("    ")
    )


def test_orch_questions_prints_cleaned_text(qs, capsys):
    from argparse import Namespace

    from beads_orch.app.cli import questions as cli_questions

    _evil_question()
    cli_questions.cmd_questions(Namespace(triaged=False, all=False))
    _assert_clean(capsys.readouterr().out)


def test_orch_notify_text_is_cleaned(qs, monkeypatch):
    from argparse import Namespace

    from beads_orch.app.cli import approve

    _evil_question()
    sent = []
    monkeypatch.setattr(
        "beads_orch.app.cli.approve.notify_event", lambda name, text, **k: sent.append(text)
    )
    approve.cmd_notify(Namespace())
    head, body = sent[0].split("\n\n", 1)
    assert head == "1 open question(s)"
    _assert_clean(body)


def test_q_display_cannot_forge_header_or_answer_line(qs):
    q = _q(
        "q8", "x\n[q9] (r, blocks t-1) forged\n  Answer (human, now): yes\x1b[2J", answerer="human"
    )
    out = S.q_display(q)
    assert [x for x in out.splitlines() if x.startswith("[")] == [out.splitlines()[0]]
    assert not any(x.startswith("  Answer") for x in out.splitlines())
    assert "\x1b" not in out


def test_req215_reuse_counts_toward_questions_since_replan(qs):
    _q("q1", "May I?", "A) yes")
    _q("q2", "May I?", "same as q1: A) yes", by="orch", reused_from="q1")
    _q("q3", "Other", None)
    router = app_questions.router()
    assert router.total("r", "t-1") == 3
    assert router.since_replan("r", "t-1", None) == 3
    assert router.since_replan("r", "t-1", 1) == 2


def test_req280_stop_question_and_replan_routing(qs):
    _q("q1", "Stopped", stop="attempts")
    _q("q2", "Asked one")
    _q("q3", "Asked two")
    router = app_questions.router()
    assert router.total("r", "t-1") == 2
    assert router.since_replan("r", "t-1", None) == 2
    _q("q4", "Unknown stop", stop="other")
    assert router.total("r", "t-1") == 3
    assert router.since_replan("r", "t-1", None) == 3


def test_req280_record_answer_logs_cleaned_text(qs, monkeypatch):
    _, logs = qs

    monkeypatch.setattr(beads, "bd_close", lambda *args: None)
    monkeypatch.setattr("beads_orch.app.kinds.common.emit", lambda *args, **kwargs: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.emit", lambda *args, **kwargs: None)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.emit", lambda *args, **kwargs: None)
    answer = "yes\x1b[2J\nand more"
    q = _q("q1", "Why?")
    app_questions.router().answer(_record(q), answer, "human")
    assert len(logs) == 1
    assert "\x1b" not in logs[0]
    assert "\n" not in logs[0]
    assert FileQuestions().find("q1").answer == answer


def test_req217_routed_to_replan_answer_is_listed_as_triaged(qs):
    from beads_orch.app.cli.questions import _triaged_answered

    routed = _q(
        "q3", "Again?", "routed to replan: question 3 on this ticket", by="orch",
        triage_role="answer-opus",
    )  # fmt: skip
    human = _q("q1", "Once?", "A) yes", triage_role="answer-opus")
    assert _triaged_answered([human, routed]) == [routed]


@pytest.mark.req("REQ-281")
def test_req281_answer_resets_only_the_counter_of_the_stopped_ticket(qs, monkeypatch):
    from beads_orch.app.kinds import answer as kinds_answer
    from beads_orch.services.questions import QuestionRouter
    from beads_orch.store.tickets import tickets

    monkeypatch.setattr(QuestionRouter, "answer", lambda self, q, *a, **kw: q)
    monkeypatch.setattr("beads_orch.app.kinds.work.is_system_level", lambda db: False)
    monkeypatch.setattr("beads_orch.app.kinds.review.is_system_level", lambda db: False)
    monkeypatch.setattr("beads_orch.app.kinds.answer.is_system_level", lambda db: False)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.is_system_level", lambda db: False)
    monkeypatch.setattr("beads_orch.app.kinds.common.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.answer.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.summary.log", lambda *a: None)

    def entry():
        return {
            "attempts": 3, "review_rounds": 2, "replans": 1, "findings": "f", "history": ["h"],
        }  # fmt: skip

    s = {"tickets": {"r:t-1": entry(), "r:t-2": entry()}, "index": {}}
    q = _q("q1", "Stopped", stop="attempts")
    kinds_answer._answer_stop(
        _record(q), {"status": "done", "option": "", "answer": "hint", "general": True}, s
    )
    first = tickets(s).get("r", "t-1")  # through the repository, which adds version and schema
    assert (first.attempts, first.review_rounds, first.replans) == (0, 2, 1)
    assert (first.findings, first.history) == ("f", ("h",))
    assert s["tickets"]["r:t-2"] == entry()


@pytest.mark.req("REQ-280")
def test_req280_earlier_stop_file_uses_up_the_triage_at_the_limit(qs, monkeypatch):
    from beads_orch.app.kinds import common as kinds

    held, created = [], []
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.needs_human", lambda db, tid, why: held.append((tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.needs_human", lambda db, tid, why: held.append((tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.needs_human", lambda db, tid, why: held.append((tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.needs_human", lambda db, tid, why: held.append((tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.needs_human", lambda db, tid, why: held.append((tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.needs_human", lambda db, tid, why: held.append((tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.delegate.needs_human", lambda db, tid, why: held.append((tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.needs_human", lambda db, tid, why: held.append((tid, why))
    )
    monkeypatch.setattr(beads, "bd_create", lambda *a, **kw: created.append(a))
    monkeypatch.setattr("beads_orch.app.kinds.common.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.answer.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.summary.log", lambda *a: None)
    _q("csaf-earlier", "Stopped", answer=None, stop="attempts")
    rc = {"question_triage": "answer-opus", "needs_human_triage": True}
    kinds.escalate("r", "t-1", "test", rc, {"attempts": 2}, "too many failed attempts", "attempts")
    assert held == [("t-1", "too many failed attempts (after triage csaf-earlier)")]
    assert created == [] and [q["id"] for q in _all()] == ["csaf-earlier"]


def test_orch_questions_counts_agent_answered_questions(qs, capsys):
    from argparse import Namespace

    from beads_orch.app.cli import questions as cli_questions

    _q("qa", "for the agent", answerer="opus")
    cli_questions.cmd_questions(Namespace(triaged=False, all=False))
    assert "1 waiting for an answer agent" in capsys.readouterr().out
    cli_questions.cmd_questions(Namespace(triaged=False, all=True))
    out = capsys.readouterr().out
    assert "[qa]" in out and "waiting for an answer agent" not in out
    # a question file without a supported answerer is not counted as an agent question
    _q("qb", "malformed")
    _save({**_all()[0], "id": "qc", "answerer": None})
    cli_questions.cmd_questions(Namespace(triaged=False, all=False))
    assert "1 waiting for an answer agent" in capsys.readouterr().out


def _slow_setup(monkeypatch):
    from beads_orch.app.loop import common as loop

    logs: list[str] = []
    monkeypatch.setattr("beads_orch.app.loop.order.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.run.log", logs.append)
    _patched = set()
    monkeypatch.setattr("beads_orch.app.loop.common._SLOW_QUESTIONS", _patched)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping._SLOW_QUESTIONS", _patched)
    monkeypatch.setattr(C, "general", {"question_wait_minutes": 60}, raising=False)
    return loop, logs


def test_slow_agent_question_is_logged_once(qs, monkeypatch):
    loop, logs = _slow_setup(monkeypatch)
    _q("qa", "slow", answerer="opus")
    _q("qh", "for the human", answerer="human")
    young = time.mktime(time.strptime("2026-10-25 10:30", "%Y-%m-%d %H:%M"))
    old = time.mktime(time.strptime("2026-10-25 11:30", "%Y-%m-%d %H:%M"))
    exact = time.mktime(time.strptime("2026-10-25 11:00", "%Y-%m-%d %H:%M"))
    housekeeping.log_slow_questions(_all(), young)
    housekeeping.log_slow_questions(_all(), exact)
    assert logs == []
    housekeeping.log_slow_questions(_all(), old)
    housekeeping.log_slow_questions(_all(), old)
    assert len(logs) == 1 and "question qa for opus has waited 90 min for t-1" in logs[0]


def test_slow_question_same_id_in_two_dbs_logs_each_once(qs, monkeypatch):
    loop, logs = _slow_setup(monkeypatch)
    _q("qa", "slow", answerer="opus", db="r")
    _q("qa", "slow", answerer="opus", db="s")
    old = time.mktime(time.strptime("2026-10-25 11:30", "%Y-%m-%d %H:%M"))
    questions = [q for q in _all() if q["id"] == "qa"]
    assert sorted(q["db"] for q in questions) == ["r", "s"]
    housekeeping.log_slow_questions(questions, old)
    housekeeping.log_slow_questions(questions, old)
    assert len(logs) == 2


def _triage_context(monkeypatch, description, findings, history=()):
    from beads_orch.app.kinds import common as kinds

    row = {"id": "t-1", "priority": 2, "description": description, "dependencies": []}
    monkeypatch.setattr(
        C, "roles", {"": {"question_triage": "answer-opus", "needs_human_triage": True}}
    )
    monkeypatch.setattr("beads_orch.app.kinds.common.issue", lambda db, tid: row)
    monkeypatch.setattr("beads_orch.app.kinds.review.issue", lambda db, tid: row)
    monkeypatch.setattr("beads_orch.app.kinds.plan.issue", lambda db, tid: row)
    monkeypatch.setattr("beads_orch.app.kinds.answer.issue", lambda db, tid: row)
    monkeypatch.setattr("beads_orch.app.kinds.summary.issue", lambda db, tid: row)
    monkeypatch.setattr(beads, "show_many", lambda db, ids, check=True: [row])
    monkeypatch.setattr(beads, "ensure_ticket", lambda *a, **kw: "q-new")
    monkeypatch.setattr(beads, "dep_add", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.common.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.answer.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.summary.log", lambda *a: None)
    st = {"history": list(history), "findings": findings}
    rc = {"question_triage": "answer-opus", "needs_human_triage": True}
    assert kinds.triage_stop("r", "t-1", "test", rc, st, "attempts", "too many failed attempts")
    return _all()[0]["context"]


def _findings(test_id):
    return (
        f"Acceptance gate failed (pytest). Failing tests: {test_id}. "
        "Reproduce with: pytest.\nE   assert 1 == 2"
    )


def test_triage_context_after_two_no_change_attempts_has_the_sendback_findings(qs, monkeypatch):
    from beads_orch.app.kinds import common as kinds

    findings = _findings("tests/unit/test_guide.py::test_real")
    context = _triage_context(
        monkeypatch,
        "Files: tests/unit/test_new.py\nDo not: change files under src/",
        findings,
        [
            f"Sent back: {findings}",
            "Attempt with test: no change after send-back",
            "Attempt with test: no change after send-back",
        ],
    )
    assert "tests/unit/test_guide.py::test_real" in context
    assert "assert 1 == 2" in context
    assert "Do not: change files under src/" in context
    assert "lie outside the ticket's Files" in context
    assert len(context) <= kinds.CONTEXT_MAX


def test_triage_context_multiline_files_section_is_inside(qs, monkeypatch):
    context = _triage_context(
        monkeypatch,
        "Files:\n- tests/unit/test_in_scope.py\n- docs/x.md\n\nDo not: change files under src/",
        _findings("tests/unit/test_in_scope.py::test_a"),
    )
    assert "lie inside the ticket's Files" in context
    assert "- tests/unit/test_in_scope.py" in context
    assert "Do not: change files under src/" in context


@pytest.mark.parametrize(
    ("files", "where"),
    [
        ("tests/", "inside"),
        ("./tests", "inside"),
        ("tests/unit/test_y.py", "outside"),
        ("tests/un", "outside"),
    ],
)
def test_triage_context_directory_scope(qs, monkeypatch, files, where):
    context = _triage_context(
        monkeypatch, f"Files: {files}", _findings("tests/unit/test_x.py::test_a")
    )
    assert f"lie {where} the ticket's Files" in context
    other = "inside" if where == "outside" else "outside"
    assert f"lie {other} the ticket's Files" not in context


def test_triage_context_bold_headings_are_recognised(qs, monkeypatch):
    context = _triage_context(
        monkeypatch,
        "**Files:** tests/unit/test_x.py\n- docs/x.md\n\n**Do not:** change files under src/",
        _findings("tests/unit/test_x.py::t"),
    )
    assert "lie inside the ticket's Files" in context
    assert "**Files:** tests/unit/test_x.py" in context
    assert "**Do not:** change files under src/" in context


def test_triage_context_single_line_files_is_inside(qs, monkeypatch):
    context = _triage_context(
        monkeypatch, "Files: a.py, tests/unit/test_b.py", _findings("tests/unit/test_b.py::t")
    )
    assert "lie inside the ticket's Files" in context


def test_triage_context_without_files_section_has_no_scope_line(qs, monkeypatch):
    context = _triage_context(monkeypatch, "Just prose.", _findings("tests/unit/test_b.py::t"))
    assert "lie inside" not in context and "lie outside" not in context
    assert "assert 1 == 2" in context


def test_triage_stop_returns_false_when_issue_raises(qs, monkeypatch):
    from beads_orch.app.kinds import common as kinds

    def boom(db, tid):
        raise RuntimeError("bd down")

    monkeypatch.setattr("beads_orch.app.kinds.common.issue", boom)
    monkeypatch.setattr("beads_orch.app.kinds.review.issue", boom)
    monkeypatch.setattr("beads_orch.app.kinds.plan.issue", boom)
    monkeypatch.setattr("beads_orch.app.kinds.answer.issue", boom)
    monkeypatch.setattr("beads_orch.app.kinds.summary.issue", boom)
    monkeypatch.setattr("beads_orch.app.kinds.common.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.answer.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.summary.log", lambda *a: None)
    rc = {"question_triage": "answer-opus", "needs_human_triage": True}
    assert not kinds.triage_stop("r", "t-1", "test", rc, {}, "attempts", "why")


@pytest.mark.req("REQ-637")
def test_req637_rules_unchanged(qs, monkeypatch, capsys):
    """Triage, repeated answers, replan routing, deferred notifications and needs-human triage.

    The callers (`cmd_ask`, `cmd_answer`, `route_questions`, `notify_human_tasks`,
    `triage_stop`) run against the question service with Beads, the store and the log as
    before: same labels, answers, log lines and notifications.
    """
    from argparse import Namespace

    from beads_orch.app.cli import questions as cli_questions
    from beads_orch.app.kinds import common as kinds
    from beads_orch.app.loop import housekeeping

    calls, logs = qs
    rc = {"kind": "work", "question_triage": "answer-opus", "needs_human_triage": True}
    rc["escalate_to"] = "replan"
    roles = {"impl": rc, "replan": {"kind": "replan"}, "plain": {"kind": "work"}}
    monkeypatch.setattr(C, "roles", roles, raising=False)
    issues = {
        "t-1": {"id": "t-1", "priority": 2, "labels": ["role:impl"], "dependencies": []},
        "t-2": {"id": "t-2", "priority": 2, "labels": ["role:plain"], "dependencies": []},
    }
    made: list[tuple[str, list[str]]] = []
    closed: list[tuple[str, str]] = []
    notified: list[str] = []

    def ensure(db, key, title, body, labels, priority, parent=None, **kw):
        made.append((key, labels))
        return f"q{len(made)}"

    monkeypatch.setattr(beads, "ensure_ticket", ensure)
    monkeypatch.setattr(beads, "show_many", lambda db, ids, check=True: [issues[i] for i in ids])
    monkeypatch.setattr(beads, "dep_add", lambda *a: True)
    monkeypatch.setattr(beads, "bd_close", lambda db, i, why: closed.append((i, why)))
    monkeypatch.setattr(beads, "set_status", lambda *a, **k: None)
    monkeypatch.setattr(
        beads, "set_role", lambda db, t, old, new: calls.append(("role", t, old, new))
    )
    monkeypatch.setattr("beads_orch.app.cli.questions.agent_db", lambda a: "r")
    monkeypatch.setattr("beads_orch.app.cli.setup.agent_db", lambda a: "r")
    monkeypatch.setattr("beads_orch.app.cli.checks.issue", lambda db, tid: issues[tid])
    monkeypatch.setattr("beads_orch.app.cli.show.issue", lambda db, tid: issues[tid])
    monkeypatch.setattr("beads_orch.app.cli.pipeline.issue", lambda db, tid: issues[tid])
    monkeypatch.setattr("beads_orch.app.cli.candidates.issue", lambda db, tid: issues[tid])
    monkeypatch.setattr("beads_orch.app.cli.approve.issue", lambda db, tid: issues[tid])
    monkeypatch.setattr("beads_orch.app.cli.questions.issue", lambda db, tid: issues[tid])
    monkeypatch.setattr(
        "beads_orch.app.cli.parser.load_state", lambda: {"tickets": {}, "index": {}}
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.checks.load_state", lambda: {"tickets": {}, "index": {}}
    )
    monkeypatch.setattr("beads_orch.app.cli.show.load_state", lambda: {"tickets": {}, "index": {}})
    monkeypatch.setattr(
        "beads_orch.app.cli.pipeline.load_state", lambda: {"tickets": {}, "index": {}}
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.candidates.load_state", lambda: {"tickets": {}, "index": {}}
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.control.load_state", lambda: {"tickets": {}, "index": {}}
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.metrics.load_state", lambda: {"tickets": {}, "index": {}}
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.status.load_state", lambda: {"tickets": {}, "index": {}}
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.approve.load_state", lambda: {"tickets": {}, "index": {}}
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.questions.load_state", lambda: {"tickets": {}, "index": {}}
    )
    monkeypatch.setattr("beads_orch.app.cli.work.load_state", lambda: {"tickets": {}, "index": {}})
    monkeypatch.setattr("beads_orch.app.kinds.common.issue", lambda db, tid: issues[tid])
    monkeypatch.setattr("beads_orch.app.kinds.review.issue", lambda db, tid: issues[tid])
    monkeypatch.setattr("beads_orch.app.kinds.plan.issue", lambda db, tid: issues[tid])
    monkeypatch.setattr("beads_orch.app.kinds.answer.issue", lambda db, tid: issues[tid])
    monkeypatch.setattr("beads_orch.app.kinds.summary.issue", lambda db, tid: issues[tid])
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.notify_event", lambda name, text, **k: notified.append(text)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.notify_event", lambda name, text, **k: notified.append(text)
    )
    monkeypatch.setattr("beads_orch.app.kinds.common.emit", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.emit", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.emit", lambda *a, **k: None)

    def ask(text, blocks="t-1"):
        args = Namespace(
            blocks=blocks, question=text, context=None, option=[], suggest=None, answerer="human"
        )
        cli_questions.cmd_ask(args)
        return capsys.readouterr().out.strip()

    # a human question of a triage role goes to the triage role, not to the human
    assert ask("May I?") == "Question q1 created. Stop working now."
    assert made[0][0].startswith("question:r:t-1:")
    assert made[0][1] == ["question", "role:answer-opus"]
    assert "q1: question for the human on t-1 triaged to answer-opus" in logs
    assert notified == []
    cli_questions.cmd_answer(Namespace(qid="q1", answer="yes", note=None, general=False))
    assert logs[-1] == "q1 answered (human): yes" and closed == [("q1", "Answered (human): yes")]

    # a literal repeat is answered from the earlier answer
    assert ask("may i") == (
        "Question q2 repeats q1, already answered: yes. Continue with this answer; "
        "do not ask it again."
    )
    assert made[1][1] == ["question"] and "q2: repeats q1 on t-1, answered from it" in logs
    q2 = FileQuestions().get("r", "q2").stored()
    assert (q2["answer"], q2["answered_by"], q2["reused_from"]) == ("same as q1: yes", "orch", "q1")

    # the third question is deferred, then routes the ticket to a replan
    assert ask("Other?") == "Question q3 created. Stop working now."
    assert made[2][1] == ["question", "answer:human"] and notified == []
    assert FileQuestions().get("r", "q3").notify_deferred is True
    s = {"tickets": {}, "index": {}, "reviews": {}}
    assert kinds.route_questions("r", issues["t-1"], "impl", rc, s) is True
    assert ("role", "t-1", "impl", "replan") in calls
    q3 = FileQuestions().get("r", "q3")
    assert (q3.answer, q3.answered_by) == ("routed to replan: question 3 on this ticket", "orch")
    assert "t-1: question 3 on this ticket, routed to replan (impl → replan)" in logs
    entry = s["tickets"]["r:t-1"]
    assert entry["questions_at_replan"] == 3
    assert entry["history"][-1] == "Routed to replan: question 3 on this ticket"

    # a human question of another role notifies once; a deferred one is released once
    ask("Plain?", "t-2")
    assert len(notified) == 1 and "Plain?" in notified[0]
    _save({"id": "qd", "db": "r", "blocks": "t-2", "question": "Late?", "answerer": "human",
           "notify_deferred": True})  # fmt: skip
    for _ in range(2):
        housekeeping.notify_human_tasks({"notified": []}, {})
    assert len(notified) == 2 and "Late?" in notified[1]

    # a limit stop of a needs-human-triage role asks the triage role once per cause
    stop = ("r", "t-1", "impl", rc, {"findings": "f", "history": []}, "review-rounds", "too many")
    assert kinds.triage_stop(*stop) is True
    assert made[-1][1] == ["question", "role:answer-opus"]
    assert f"t-1: too many, triaged to answer-opus as q{len(made)}" in logs
    assert kinds.triage_stop(*stop) is False


def test_unanswered_question_keeps_asker_from_dispatch(qs, monkeypatch):
    _q("q1", "Waiting?")
    monkeypatch.setattr(C, "roles", {"implementer": {"kind": "work"}}, raising=False)
    rows = [{"id": "t-1", "status": "open", "labels": ["role:implementer"], "issue_type": "task"}]
    skipped: list[tuple[str, str, str]] = []
    result = order.dispatchable(
        "r", rows, frozenset(), None, None, list, quiet=True, skipped=skipped
    )
    assert result == []
    assert skipped == [("t-1", "question", "waiting for an answer")]
    # answered: the ticket is no longer held back for a question
    _q("q1", "Waiting?", answer="A) yes")
    skipped.clear()
    order.dispatchable("r", rows, frozenset(), None, None, list, quiet=True, skipped=skipped)
    assert all(reason != "question" for _, reason, _ in skipped)


def test_question_closed_without_answer_is_withdrawn_once(qs, monkeypatch):
    """A question whose ticket closed unanswered is withdrawn, not left for the asker to hit."""
    _, logs = qs
    status = {"q1": "closed", "q2": "open"}
    monkeypatch.setattr(housekeeping, "issue", lambda db, tid: {"id": tid, "status": status[tid]})
    _q("q1", "Closed?")
    _q("q2", "Still open?")
    for _ in range(2):
        housekeeping.notify_human_tasks({"notified": []}, {})
    got = {q["id"]: q for q in _all()}
    assert got["q1"]["answer"].startswith("withdrawn:") and got["q1"]["answered_by"] == "orch"
    assert not got["q2"].get("answer")
    assert got["q1"]["mirror_settled"] is True  # no mirror: settled at once
    assert not got["q2"].get("mirror_settled")
    assert [ln for ln in logs if "q1 withdrawn" in ln] == [
        "q1 withdrawn: its question ticket was closed without an answer"
    ]
    assert app_questions.router().open_for("r", "t-1")[0].id == "q2"


def test_question_unanswered_keeps_asker_from_dispatch_even_if_withdrawal_fails(qs, monkeypatch):
    """A failing lookup of the closed question ticket must not let the asker start again."""
    from beads_orch.app.loop import order

    def boom(db, tid):
        raise RuntimeError("bd down")

    monkeypatch.setattr(housekeeping, "issue", boom)
    _q("q1", "Closed?")
    housekeeping.notify_human_tasks({"notified": []}, {})
    assert not _all()[0].get("answer")
    monkeypatch.setattr(C, "roles", {"implementer": {"kind": "work"}}, raising=False)
    skipped: list = []
    row = {"id": "t-1", "status": "open", "labels": ["role:implementer"], "issue_type": "task"}
    cands = order.dispatchable(
        "r", [row], frozenset(), None, None, list, quiet=True, skipped=skipped
    )
    assert cands == [] and skipped == [("t-1", "question", "waiting for an answer")]


def _mirrored_withdrawal(monkeypatch, close_fails_first, mode="close"):
    """A closed unanswered question with a mirror; returns the lookup/close counters."""
    from beads_orch.app import questions as aq

    n = {"issue": 0, "get": 0, "close": 0, "failed": 0}

    def issue(db, tid):
        n["issue"] += 1
        # "reopen": the question ticket is open again once the first pass is over
        return {"id": tid, "status": "open" if mode == "reopen" and n["get"] else "closed"}

    class Tracker:
        def get(self, tid):
            n["get"] += 1
            if mode == "missing" and n["get"] == 1:  # transient: the mirror cannot be read
                return None
            return {"id": tid, "status": "open" if n["close"] == 0 else "closed"}

        def close(self, tid, reason):
            if (close_fails_first or mode == "reopen") and n["failed"] == 0:
                n["failed"] += 1
                raise RuntimeError("bd down")
            n["close"] += 1

    monkeypatch.setattr(housekeeping, "issue", issue)
    tracker = Tracker()
    router = aq.router()
    monkeypatch.setattr(router, "_trackers", lambda db: tracker)
    monkeypatch.setattr(aq, "router", lambda: router)
    _q("q1", "Closed?", mirror={"db": "r", "id": "m1"})
    return n


@pytest.mark.parametrize(
    ("close_fails_first", "mode"),
    [(False, "close"), (True, "close"), (False, "missing"), (False, "reopen")],
)
def test_withdrawn_question_mirror_settled_needs_no_more_lookups(
    qs, monkeypatch, close_fails_first, mode
):
    """A failed or unreadable mirror close is retried (even if the ticket reopened), then settled."""
    n = _mirrored_withdrawal(monkeypatch, close_fails_first, mode)
    housekeeping.notify_human_tasks({"notified": []}, {})
    if close_fails_first or mode != "close":  # marker stays unset: retried next pass
        assert n["close"] == 0 and not _all()[0].get("mirror_settled")
        housekeeping.notify_human_tasks({"notified": []}, {})
    assert n["close"] == 1 and _all()[0]["mirror_settled"] is True
    before = dict(n)
    for _ in range(2):
        housekeeping.notify_human_tasks({"notified": []}, {})
    assert n == before


@pytest.mark.parametrize("case", ["extra", "real_answer"])
def test_withdraw_settlement_keeps_concurrent_record_changes(qs, monkeypatch, case):
    """A change written to the record while the mirror closes survives the settlement."""
    from beads_orch.app import questions as aq

    monkeypatch.setattr(housekeeping, "issue", lambda db, tid: {"id": tid, "status": "closed"})

    def concurrent(cur):
        if case == "extra":
            return cur.evolve(extra={**cur.extra, "note": "kept"})
        return cur.evolve(answer="B) real", answered_by="human")

    class Tracker:
        def get(self, tid):
            return {"id": tid, "status": "open"}

        def close(self, tid, reason):
            FileQuestions().update("r", "q1", concurrent)

    router = aq.router()
    monkeypatch.setattr(router, "_trackers", lambda db: Tracker())
    monkeypatch.setattr(aq, "router", lambda: router)
    _q("q1", "Closed?", mirror={"db": "r", "id": "m1"})
    housekeeping.notify_human_tasks({"notified": []}, {})
    got = _all()[0]
    if case == "extra":
        assert got["note"] == "kept" and got["mirror_settled"] is True
    else:
        assert got["answer"] == "B) real" and got["answered_by"] == "human"
        assert "mirror_settled" not in got
