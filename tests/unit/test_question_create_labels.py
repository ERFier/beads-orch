"""A question ticket never runs as implementation work (beads-orch-uybjp)."""

from __future__ import annotations

from beads_orch.app import questions as app_questions


def test_question_created_below_a_role_epic_does_not_inherit_its_labels(monkeypatch):
    seen: dict = {}

    def fake(db, key, title, body, labels, priority, parent, **kw):
        seen.update(labels=labels, parent=parent, **kw)
        return "q-1"

    monkeypatch.setattr(app_questions.beads, "ensure_ticket", fake)
    app_questions.LegacyQuestionEffects().ensure_ticket(
        "r", "k", "t", "b", ["question", "role:answer-opus"], 1, under="r-1.2"
    )
    assert seen["inherit_labels"] is False and seen["labels"] == ["question", "role:answer-opus"]
