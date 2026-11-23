"""REQ-237 (e): an attempt-check failure counts exactly one attempt, no rerun (home: dispatch).

Split from test_req_gate_rerun.py (REQ-761): the case drives `app.kinds.work.process_work`.
"""

from __future__ import annotations

import sys
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from beads_orch.app.agents import Part
from beads_orch.app.kinds import common as kinds
from beads_orch.app.kinds import work
from tests.integration import test_req_gate_rerun as base

pytestmark = pytest.mark.component("dispatch")

POSIX = pytest.mark.skipif(sys.platform == "win32", reason="POSIX only")

cfg, repo = base.cfg, base.repo
_issue, _popen_spy = base._issue, base._popen_spy


@POSIX
def test_req237_e_check_failure_counts_exactly_one_attempt(repo, cfg, monkeypatch):
    cfg["attempt_check_command"] = "true"
    cfg["gate_rerun"] = "true"
    calls = _popen_spy(monkeypatch)
    st = {"attempts": 0, "history": []}
    s = {"tickets": {"db:t-1": st}}
    i = _issue('printf check > "$ORCH_GATE_STATUS"; exit 1')
    monkeypatch.setattr("beads_orch.app.kinds.common._select_tool", lambda *a, **k: "fake")
    monkeypatch.setattr("beads_orch.app.kinds.rank._select_tool", lambda *a, **k: "fake")
    monkeypatch.setattr("beads_orch.app.kinds.work.ticket_worktree", lambda *a: (str(repo), "b"))
    monkeypatch.setattr("beads_orch.app.kinds.common.set_status", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.set_status", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.set_status", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.set_status", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.set_status", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.review.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.plan.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.answer.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.rank.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.work.ticket_base", lambda *a: "main")
    monkeypatch.setattr("beads_orch.app.kinds.review.ticket_base", lambda *a: "main")
    monkeypatch.setattr("beads_orch.app.kinds.plan.ticket_base", lambda *a: "main")
    monkeypatch.setattr("beads_orch.app.kinds.work.resolution_of", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.resolution_of", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.sync_with_base", lambda *a, **k: True)
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.reference_lease", lambda *a, **k: nullcontext(("/snap", []))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.reference_lease", lambda *a, **k: nullcontext(("/snap", []))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.reference_lease", lambda *a, **k: nullcontext(("/snap", []))
    )
    monkeypatch.setattr("beads_orch.app.kinds.common.render", lambda *a, **k: "p")
    monkeypatch.setattr("beads_orch.app.kinds.rank.render", lambda *a, **k: "p")
    monkeypatch.setattr("beads_orch.app.kinds.summary.render", lambda *a, **k: "p")
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.render_parts", lambda *a, **k: [Part("", "role-prompt", "p")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.render_parts", lambda *a, **k: [Part("", "role-prompt", "p")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.render_parts", lambda *a, **k: [Part("", "role-prompt", "p")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.render_parts", lambda *a, **k: [Part("", "role-prompt", "p")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.ticket_context_parts", lambda *a, **k: [Part("", "ticket", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.ticket_context_parts", lambda *a, **k: [Part("", "ticket", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.ticket_context_parts", lambda *a, **k: [Part("", "ticket", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.ticket_context_parts", lambda *a, **k: [Part("", "ticket", "")]
    )
    monkeypatch.setattr(kinds, "ticket_context", lambda *a: "")
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr("beads_orch.app.kinds.common.route_questions", lambda *a: False)
    monkeypatch.setattr("beads_orch.app.kinds.work.route_questions", lambda *a: False)
    monkeypatch.setattr("beads_orch.app.kinds.common.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.work.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.review.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.plan.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.answer.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.rank.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr(
        "beads_orch.app.kinds.common._questions",
        lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work._questions",
        lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan._questions",
        lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer._questions",
        lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
    )
    monkeypatch.setattr("beads_orch.app.kinds.work.unresolved_merge", lambda *a: [])
    monkeypatch.setattr("beads_orch.app.kinds.work.unmerged_paths", lambda *a: [])
    monkeypatch.setattr("beads_orch.app.kinds.work.commit_all", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.commit_subject", lambda *a, **k: "s")
    monkeypatch.setattr("beads_orch.app.kinds.work.commit_body", lambda *a: "b")
    monkeypatch.setattr("beads_orch.app.kinds.work.ensure_base", lambda *a, **k: ("ok", []))
    monkeypatch.setattr("beads_orch.app.kinds.review.ensure_base", lambda *a, **k: ("ok", []))
    monkeypatch.setattr(kinds, "escalate", lambda *a: pytest.fail("escalated after one attempt"))
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.emit", lambda *a, **k: pytest.fail("ticket_done emitted")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.emit", lambda *a, **k: pytest.fail("ticket_done emitted")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.delegate.emit", lambda *a, **k: pytest.fail("ticket_done emitted")
    )
    work.process_work("db", i, "w", {"kind": "work"}, s)
    assert st["attempts"] == 1
    assert st["history"][-1].startswith("Attempt with w: Attempt check failed (")
    assert len(calls) == 1  # no rerun
    assert "gate_ok" not in st
