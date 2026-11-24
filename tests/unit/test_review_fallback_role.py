"""The review fallback of a ticket expects the role the ticket gets (REQ-705, ADR-0165).

An in-process case: it replaces the Beads reads and writes of `process_review` by stand-ins, so
it lives in the unit tier, where the REQ-761 import rule does not apply.
"""

from __future__ import annotations

import contextlib

import pytest

from beads_orch.app.kinds import common as kinds
from beads_orch.app.kinds import review as kinds_review
from beads_orch.platform.config import C

REPO = "csaf-toolkit"


def _scene705(monkeypatch, *, tickets, branch="feature/x", member_labels=("security-sensitive",)):
    rows = {
        "epic": {"id": "epic", "labels": []},
        "m.1": {"id": "m.1", "labels": [*member_labels, "role:impl-simple"]},
        "solo": {"id": "solo", "labels": ["security-sensitive", "change:x", "role:impl-simple"]},
        "m.1.4": {"id": "m.1.4", "labels": ["security-sensitive", "role:impl-simple"]},
    }
    rec = {
        "epic": "epic",
        "format": "openspec",
        "tickets": {t: {} for t in tickets},
        "integration": True,
        "integration_branch": branch,
        "node": "tickets",
    }
    monkeypatch.setattr("beads_orch.app.kinds.common.issue", lambda db, tid: rows[tid])
    monkeypatch.setattr("beads_orch.app.kinds.review.issue", lambda db, tid: rows[tid])
    monkeypatch.setattr("beads_orch.app.kinds.plan.issue", lambda db, tid: rows[tid])
    monkeypatch.setattr("beads_orch.app.kinds.answer.issue", lambda db, tid: rows[tid])
    monkeypatch.setattr("beads_orch.app.kinds.summary.issue", lambda db, tid: rows[tid])
    monkeypatch.setattr(C, "general", {"security_review_role": "security-review"}, raising=False)
    return {"specs": {f"{REPO}:openspec/changes/x": rec}}


@pytest.mark.req("REQ-705")
@pytest.mark.parametrize(
    ("tid", "role", "accepted"),
    [
        ("m.1", "review", True),
        ("m.1", "security-review", False),
        ("solo", "security-review", True),
        ("solo", "review", False),
    ],
)
def test_req705_fallback_check_expects_the_role(monkeypatch, tid, role, accepted):
    s = _scene705(monkeypatch, tickets=("m.1",))
    monkeypatch.setattr(
        C,
        "roles",
        {"impl-simple": {"kind": "work", "review_role": "review"}, "review": {}},
        raising=False,
    )
    impl = {
        **kinds.issue(REPO, tid),
        "labels": [*kinds.issue(REPO, tid)["labels"], "awaiting-review"],
    }
    rid = "rev-1"
    review = {"id": rid, "labels": [f"role:{role}"], "description": f"Review of {tid}"}
    monkeypatch.setattr("beads_orch.app.kinds.common.issue", lambda db, t: impl)
    monkeypatch.setattr("beads_orch.app.kinds.review.issue", lambda db, t: impl)
    monkeypatch.setattr("beads_orch.app.kinds.plan.issue", lambda db, t: impl)
    monkeypatch.setattr("beads_orch.app.kinds.answer.issue", lambda db, t: impl)
    monkeypatch.setattr("beads_orch.app.kinds.summary.issue", lambda db, t: impl)
    monkeypatch.setattr("beads_orch.store.shared.review_of", lambda i: tid)
    monkeypatch.setattr("beads_orch.app.shared.adopt", lambda *a, **k: None)
    monkeypatch.setattr(kinds_review, "_process_review", lambda *a, **k: None)
    linked: list = []
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.needs_human", lambda *a, **k: linked.append("human")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.needs_human", lambda *a, **k: linked.append("human")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.needs_human", lambda *a, **k: linked.append("human")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.needs_human", lambda *a, **k: linked.append("human")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.needs_human", lambda *a, **k: linked.append("human")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.needs_human", lambda *a, **k: linked.append("human")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.delegate.needs_human", lambda *a, **k: linked.append("human")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.needs_human", lambda *a, **k: linked.append("human")
    )
    monkeypatch.setattr(kinds_review, "_change_review_record", lambda *a: None)

    class Repo:
        def review(self, db, r):
            return None

        def link_review(self, db, r, t):
            linked.append("linked")

    monkeypatch.setattr("beads_orch.app.kinds.common.ticket_repo", lambda s: Repo())
    monkeypatch.setattr("beads_orch.app.kinds.review.ticket_repo", lambda s: Repo())
    monkeypatch.setattr("beads_orch.app.kinds.plan.ticket_repo", lambda s: Repo())
    monkeypatch.setattr("beads_orch.app.kinds.answer.ticket_repo", lambda s: Repo())
    monkeypatch.setattr("beads_orch.app.kinds.summary.ticket_repo", lambda s: Repo())

    @contextlib.contextmanager
    def work(*a, **k):
        yield None

    monkeypatch.setattr("beads_orch.app.kinds.common._work", work)
    monkeypatch.setattr("beads_orch.app.kinds.work._work", work)
    monkeypatch.setattr("beads_orch.app.kinds.review._work", work)
    monkeypatch.setattr("beads_orch.app.kinds.plan._work", work)
    monkeypatch.setattr("beads_orch.app.kinds.rank._work", work)
    kinds_review.process_review(REPO, review, role, {}, s)
    assert (linked == ["linked"]) is accepted
