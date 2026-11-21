"""The dispatcher never runs a work role on a question ticket (beads-orch-uybjp.6)."""

from __future__ import annotations

import pytest

from beads_orch.app.loop import order
from beads_orch.platform.config import C


@pytest.fixture
def dispatch_env(monkeypatch):
    monkeypatch.setattr(order, "_full", lambda db, r: r)
    monkeypatch.setattr(order, "held_change", lambda *_: None)
    monkeypatch.setattr(order, "target_red_held", lambda *_: None)
    monkeypatch.setattr(order, "log", lambda *_: None)
    monkeypatch.setattr(C, "repos", {"lib": {}}, raising=False)


def _dispatched(role_kind: str, monkeypatch, dispatch_env) -> list[str]:
    monkeypatch.setattr(C, "roles", {"r": {"kind": role_kind}}, raising=False)
    rows = [
        {"id": "lib-1", "status": "open", "labels": ["question", "role:r"]},
        {"id": "lib-2", "status": "open", "labels": ["role:r"]},
    ]
    got = order.dispatchable("lib", rows, frozenset(), None, {}, lambda: rows, quiet=True)
    return [c.issue["id"] for c in got]


def test_question_with_a_work_role_is_not_dispatched(monkeypatch, dispatch_env):
    assert _dispatched("work", monkeypatch, dispatch_env) == ["lib-2"]


def test_question_with_a_non_work_role_is_still_dispatched(monkeypatch, dispatch_env):
    assert _dispatched("answer", monkeypatch, dispatch_env) == ["lib-1", "lib-2"]
