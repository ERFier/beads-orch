"""Unit tests for the question-triage helpers in state.py (REQ-213, REQ-215)."""

from __future__ import annotations

import time

import pytest

from beads_orch import state as S
from beads_orch.config import C


@pytest.fixture
def qs(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "qdir", tmp_path / "questions", raising=False)
    calls = []
    monkeypatch.setattr(S, "label_add", lambda db, t, lb: calls.append(("add", db, t, lb)))
    monkeypatch.setattr(S, "label_rm", lambda db, t, lb: calls.append(("rm", db, t, lb)))
    logs = []
    monkeypatch.setattr(S, "log", logs.append)
    return calls, logs


def _q(qid, text, answer=None, by="human", at="2026-10-25 10:00", **kw):
    q = {"id": qid, "db": "r", "blocks": "t-1", "question": text, "asked_at": at, "answer": answer}
    if answer:
        q.update(answered_by=by, answered_at=at)
    q.update(kw)
    S.q_save(q)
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
    found = S.reusable_answer("r", "t-1", asked)
    assert (found["id"] if found else None) == expect, scenario


def test_req215_reusable_answer_newest_and_scoped(qs):
    _q("q1", "Same?", answer="old", at="2026-10-25 09:00")
    _q("q2", "Same?", answer="new", at="2026-10-25 11:00")
    _q("q3", "Same?", answer="other ticket", at="2026-10-25 12:00", blocks="t-2")
    _q("q4", "Same?")
    assert S.reusable_answer("r", "t-1", "Same?")["id"] == "q2"
    assert S.reusable_answer("other", "t-1", "Same?") is None


def test_req213_triage_question(qs):
    calls, logs = qs
    q = _q("q9", "No pip?", answerer="human", notify_deferred=True)
    S.triage_question(q, "answer-opus")
    assert calls == [("rm", "r", "q9", "answer:human"), ("add", "r", "q9", "role:answer-opus")]
    saved = S.q_by_any_id("q9")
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

    from beads_orch import cli

    _evil_question()
    cli.cmd_questions(Namespace(triaged=False, all=False))
    _assert_clean(capsys.readouterr().out)


def test_orch_notify_text_is_cleaned(qs, monkeypatch):
    from argparse import Namespace

    from beads_orch import cli

    _evil_question()
    sent = []
    monkeypatch.setattr(cli, "notify_event", lambda name, text, **k: sent.append(text))
    cli.cmd_notify(Namespace())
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
    assert S.question_total("r", "t-1") == 3
    assert S.questions_since_replan("r", "t-1", None) == 3
    assert S.questions_since_replan("r", "t-1", {"questions_at_replan": 1}) == 2


def test_req280_stop_question_and_replan_routing(qs):
    _q("q1", "Stopped", stop="attempts")
    _q("q2", "Asked one")
    _q("q3", "Asked two")
    assert S.question_total("r", "t-1") == 2
    assert S.questions_since_replan("r", "t-1", None) == 2
    _q("q4", "Unknown stop", stop="other")
    assert S.question_total("r", "t-1") == 3
    assert S.questions_since_replan("r", "t-1", None) == 3


def test_req280_record_answer_logs_cleaned_text(qs, monkeypatch):
    _, logs = qs
    monkeypatch.setattr(S, "bd_close", lambda *args: None)
    monkeypatch.setattr(S, "emit", lambda *args, **kwargs: None)
    answer = "yes\x1b[2J\nand more"
    q = _q("q1", "Why?")
    S.record_answer(q, answer, "human")
    assert len(logs) == 1
    assert "\x1b" not in logs[0]
    assert "\n" not in logs[0]
    assert S.q_by_any_id("q1")["answer"] == answer


def test_req217_routed_to_replan_answer_is_listed_as_triaged(qs):
    from beads_orch.cli import _triaged_answered

    routed = _q(
        "q3", "Again?", "routed to replan: question 3 on this ticket", by="orch",
        triage_role="answer-opus",
    )  # fmt: skip
    human = _q("q1", "Once?", "A) yes", triage_role="answer-opus")
    assert _triaged_answered([human, routed]) == [routed]


@pytest.mark.req("REQ-281")
def test_req281_answer_resets_only_the_counter_of_the_stopped_ticket(qs, monkeypatch):
    from beads_orch import kinds
    from beads_orch.store.tickets import tickets

    monkeypatch.setattr(kinds, "record_answer", lambda *a, **kw: None)
    monkeypatch.setattr(kinds, "is_system_level", lambda db: False)
    monkeypatch.setattr(kinds, "log", lambda *a: None)

    def entry():
        return {
            "attempts": 3, "review_rounds": 2, "replans": 1, "findings": "f", "history": ["h"],
        }  # fmt: skip

    s = {"tickets": {"r:t-1": entry(), "r:t-2": entry()}, "index": {}}
    q = _q("q1", "Stopped", stop="attempts")
    kinds._answer_stop(q, {"status": "done", "option": "", "answer": "hint", "general": True}, s)
    first = tickets(s).get("r", "t-1")  # through the repository, which adds version and schema
    assert (first.attempts, first.review_rounds, first.replans) == (0, 2, 1)
    assert (first.findings, first.history) == ("f", ("h",))
    assert s["tickets"]["r:t-2"] == entry()


@pytest.mark.req("REQ-280")
def test_req280_earlier_stop_file_uses_up_the_triage_at_the_limit(qs, monkeypatch):
    from beads_orch import kinds

    held, created = [], []
    monkeypatch.setattr(kinds, "needs_human", lambda db, tid, why: held.append((tid, why)))
    monkeypatch.setattr(kinds, "bd_create", lambda *a, **kw: created.append(a))
    monkeypatch.setattr(kinds, "log", lambda *a: None)
    _q("csaf-earlier", "Stopped", answer=None, stop="attempts")
    rc = {"question_triage": "answer-opus", "needs_human_triage": True}
    kinds.escalate("r", "t-1", "test", rc, {"attempts": 2}, "too many failed attempts", "attempts")
    assert held == [("t-1", "too many failed attempts (after triage csaf-earlier)")]
    assert created == [] and [q["id"] for q in S.q_all()] == ["csaf-earlier"]


def test_orch_questions_counts_agent_answered_questions(qs, capsys):
    from argparse import Namespace

    from beads_orch import cli

    _q("qa", "for the agent", answerer="opus")
    cli.cmd_questions(Namespace(triaged=False, all=False))
    assert "1 waiting for an answer agent" in capsys.readouterr().out
    cli.cmd_questions(Namespace(triaged=False, all=True))
    out = capsys.readouterr().out
    assert "[qa]" in out and "waiting for an answer agent" not in out
    # a question file without a supported answerer is not counted as an agent question
    _q("qb", "malformed")
    S.q_save({**S.q_all()[0], "id": "qc", "answerer": None})
    cli.cmd_questions(Namespace(triaged=False, all=False))
    assert "1 waiting for an answer agent" in capsys.readouterr().out


def _slow_setup(monkeypatch):
    from beads_orch import loop

    logs: list[str] = []
    monkeypatch.setattr(loop, "log", logs.append)
    monkeypatch.setattr(loop, "_SLOW_QUESTIONS", set())
    monkeypatch.setattr(C, "general", {"question_wait_minutes": 60}, raising=False)
    return loop, logs


def test_slow_agent_question_is_logged_once(qs, monkeypatch):
    loop, logs = _slow_setup(monkeypatch)
    _q("qa", "slow", answerer="opus")
    _q("qh", "for the human", answerer="human")
    young = time.mktime(time.strptime("2026-10-25 10:30", "%Y-%m-%d %H:%M"))
    old = time.mktime(time.strptime("2026-10-25 11:30", "%Y-%m-%d %H:%M"))
    exact = time.mktime(time.strptime("2026-10-25 11:00", "%Y-%m-%d %H:%M"))
    loop.log_slow_questions(S.q_all(), young)
    loop.log_slow_questions(S.q_all(), exact)
    assert logs == []
    loop.log_slow_questions(S.q_all(), old)
    loop.log_slow_questions(S.q_all(), old)
    assert len(logs) == 1 and "question qa for opus has waited 90 min for t-1" in logs[0]


def test_slow_question_same_id_in_two_dbs_logs_each_once(qs, monkeypatch):
    loop, logs = _slow_setup(monkeypatch)
    _q("qa", "slow", answerer="opus", db="r")
    _q("qa", "slow", answerer="opus", db="s")
    old = time.mktime(time.strptime("2026-10-25 11:30", "%Y-%m-%d %H:%M"))
    questions = [q for q in S.q_all() if q["id"] == "qa"]
    assert sorted(q["db"] for q in questions) == ["r", "s"]
    loop.log_slow_questions(questions, old)
    loop.log_slow_questions(questions, old)
    assert len(logs) == 2


def _triage_context(monkeypatch, description, findings, history=()):
    from beads_orch import kinds

    saved = []
    monkeypatch.setattr(kinds, "issue", lambda db, tid: {"priority": 2, "description": description})
    monkeypatch.setattr(kinds, "ensure_ticket", lambda *a, **kw: "q-new")
    monkeypatch.setattr(kinds, "complete_ask", lambda q, blocked: None)
    monkeypatch.setattr(kinds, "q_save", saved.append)
    monkeypatch.setattr(kinds, "log", lambda *a: None)
    st = {"history": list(history), "findings": findings}
    rc = {"question_triage": "answer-opus", "needs_human_triage": True}
    assert kinds.triage_stop("r", "t-1", "test", rc, st, "attempts", "too many failed attempts")
    return saved[0]["context"]


def _findings(test_id):
    return (
        f"Acceptance gate failed (pytest). Failing tests: {test_id}. "
        "Reproduce with: pytest.\nE   assert 1 == 2"
    )


def test_triage_context_after_two_no_change_attempts_has_the_sendback_findings(qs, monkeypatch):
    from beads_orch import kinds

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
    from beads_orch import kinds

    def boom(db, tid):
        raise RuntimeError("bd down")

    monkeypatch.setattr(kinds, "issue", boom)
    monkeypatch.setattr(kinds, "log", lambda *a: None)
    rc = {"question_triage": "answer-opus", "needs_human_triage": True}
    assert not kinds.triage_stop("r", "t-1", "test", rc, {}, "attempts", "why")
