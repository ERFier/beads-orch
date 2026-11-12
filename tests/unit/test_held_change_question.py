"""A question that blocks the resolution ticket passes the change hold (beads-orch-js9i)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beads_orch.app import gitops
from beads_orch.store.questions import question_from


def _question_repo(rows):
    """A question repository over stored dicts, filtered like `FileQuestions.questions`."""
    recs = [question_from(r) for r in rows]

    def questions(db=None, blocks=None):
        return iter(
            [
                r
                for r in recs
                if (db is None or r.db == db) and (blocks is None or r.blocks == blocks)
            ]
        )

    return SimpleNamespace(questions=questions)


STATE = {
    "specs": {
        "db:x": {
            "integration": True,
            "epic": "e-1",
            "conflict": ["a.py"],
            "conflict_ticket": "e-1.1",
            "tickets": {},
        }
    }
}
QUESTIONS = [
    {"db": "db", "id": "e-1.7", "blocks": "e-1.1"},
    {"db": "db", "id": "e-1.8", "blocks": "e-1.3"},
]


@pytest.mark.parametrize(("tid", "held"), [("e-1.7", False), ("e-1.8", True), ("e-1.3", True)])
def test_a_question_blocking_the_resolution_ticket_passes_the_hold(monkeypatch, tid, held):
    monkeypatch.setattr(gitops, "question_repo", lambda: _question_repo(QUESTIONS))
    assert (gitops.held_change("db", tid, STATE) is not None) is held


def test_the_review_of_the_resolution_ticket_passes_the_hold(monkeypatch):
    monkeypatch.setattr(
        gitops, "question_repo", lambda: SimpleNamespace(questions=lambda *a: iter(()))
    )
    s = {**STATE, "reviews": {"db:e-1.9": "e-1.1"}}
    assert gitops.held_change("db", "e-1.9", s) is None  # ADR-0038
    assert gitops.held_change("db", "e-1.3", s) is not None
