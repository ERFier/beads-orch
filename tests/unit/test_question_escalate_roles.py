"""Escalating a question drops every role label of its answer ticket, or fails loudly.

`QuestionRouter.escalate(..., ticket=...)` must remove each `role:*` label of the answer ticket
before it adds `answer:human` and reopens the ticket. When the ticket cannot be read or is not
found, or a label cannot be removed, the error propagates before the question is escalated, the
ticket is reopened or anybody is notified. Role labels removed before a failing removal may
already be gone (removals run one at a time, in sorted order), so a retry finishes the job.
"""

from __future__ import annotations

import pytest

from beads_orch.services.questions import AnswerTicket
from tests.unit.test_question_router import REPO, Env


def _answer_ticket_with_roles(env: Env):
    env.ask(answerer="opus")
    rec = env.only
    env.repo.issues[rec.id]["status"] = "in_progress"
    env.repo.issues[rec.id]["labels"] = ["question", "role:impl-complex", "role:answer-opus"]
    return rec


def _assert_untouched(env: Env, rec, labels: list[str], before) -> None:
    assert env.labels(rec.id) == labels
    assert "answer:human" not in env.labels(rec.id)
    assert env.repo.issues[rec.id]["status"] == "in_progress"
    assert env.effects.notified == []
    assert env.store.get(REPO, rec.id) == before


def test_question_escalation_drops_every_role_label():
    env = Env("impl-complex")
    rec = _answer_ticket_with_roles(env)
    env.router.escalate(rec, "needs a human", ticket=AnswerTicket(REPO, rec.id, "answer-opus"))
    labels = env.labels(rec.id)
    assert "answer:human" in labels and not [lb for lb in labels if lb.startswith("role:")]
    assert "question" in labels
    assert env.repo.issues[rec.id]["status"] == "open"


def test_question_escalation_fails_when_the_ticket_cannot_be_read(monkeypatch):
    env = Env("impl-complex")
    rec = _answer_ticket_with_roles(env)
    labels = list(env.labels(rec.id))
    before = env.store.get(REPO, rec.id)

    def unreadable(issue_id, *, check=True):
        raise RuntimeError("tracker unavailable")

    monkeypatch.setattr(env.repo, "get", unreadable)
    with pytest.raises(RuntimeError, match="tracker unavailable"):
        env.router.escalate(rec, "needs a human", ticket=AnswerTicket(REPO, rec.id, "answer-opus"))
    _assert_untouched(env, rec, labels, before)


def test_question_escalation_fails_when_the_ticket_is_missing(monkeypatch):
    env = Env("impl-complex")
    rec = _answer_ticket_with_roles(env)
    labels = list(env.labels(rec.id))
    before = env.store.get(REPO, rec.id)
    monkeypatch.setattr(env.repo, "get", lambda issue_id, *, check=True: None)  # not found
    with pytest.raises(RuntimeError, match="not escalated"):
        env.router.escalate(rec, "needs a human", ticket=AnswerTicket(REPO, rec.id, "answer-opus"))
    _assert_untouched(env, rec, labels, before)


def test_question_escalation_fails_when_a_role_label_cannot_be_removed(monkeypatch):
    env = Env("impl-complex")
    rec = _answer_ticket_with_roles(env)
    labels = list(env.labels(rec.id))
    before = env.store.get(REPO, rec.id)
    calls: list[tuple[str, str, bool]] = []

    def refuse(issue_id, label, *, check=False):
        calls.append((issue_id, label, check))
        raise RuntimeError("label removal refused")

    monkeypatch.setattr(env.repo, "remove_label", refuse)
    with pytest.raises(RuntimeError, match="label removal refused"):
        env.router.escalate(rec, "needs a human", ticket=AnswerTicket(REPO, rec.id, "answer-opus"))
    assert calls and all(check is True for _, _, check in calls)
    _assert_untouched(env, rec, labels, before)
