"""Instance fields, status and hold order of orch-flow instances (REQ-431).

The kind, step, loop, path and queue cases moved to test_flowview.py (ADR-0143).
"""

from __future__ import annotations

import pytest

from beads_orch import beads
from beads_orch.graph import HOLD_ORDER, instance, instance_id, status_of


def row(tid="app-1", **kwargs):
    return {"id": tid, "title": "Example", "status": "open", "labels": [], **kwargs}


def test_req431_review_ticket():
    r = row("app-4.2.1", labels=["role:reviewer"])
    assert instance("app", r, "review", "ticket:review")["role"] == "reviewer"


def test_req431_same_id_two_repos():
    assert instance_id("a", "x-1") == "a:x-1"
    assert instance_id("b", "x-1") == "b:x-1"


def test_req431_instance_fields():
    r = row("app-1", title="Line one\nline two", labels=["role:worker", "needs-human"])
    assert instance("app", r, "ticket", "ticket:needs-human") == {
        "id": "app:app-1",
        "kind": "ticket",
        "repo": "app",
        "title": "Line one",
        "status": "needs-human",
        "step": "ticket:needs-human",
        "role": "worker",
    }
    assert instance("app", row(), "ticket", "ticket:start")["role"] is None


@pytest.mark.parametrize(
    ("r", "expected"),
    [
        pytest.param(row(labels=["needs-human"]), "needs-human", id="req431_hold_label_status"),
        pytest.param(row(labels=["awaiting-repo", "ready-to-merge"]), "ready-to-merge", id="order"),
        pytest.param(
            row(labels=["awaiting-repo", "awaiting-review", "needs-human"]),
            "needs-human",
            id="first",
        ),
        pytest.param(row(status="in_progress"), "in_progress", id="no-hold"),
        pytest.param(
            row(status="closed", labels=["awaiting-review"]), "awaiting-review", id="closed"
        ),
    ],
)
def test_status_of(r, expected):
    assert status_of(r) == expected


def test_hold_order_matches_beads():
    assert set(HOLD_ORDER) == beads.HOLD_LABELS
