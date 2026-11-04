"""A ticket job that ends without starting an agent logs why (beads-orch-ae84.6)."""

from __future__ import annotations

import pytest

from beads_orch import kinds


@pytest.mark.parametrize(
    ("worktree", "claim", "reason"),
    [
        (None, True, "no worktree"),
        (("/tmp/wt", "feature/x"), False, "ticket not claimed"),
    ],
)
def test_dispatch_no_agent_started_reason_is_logged(monkeypatch, worktree, claim, reason):
    lines: list[str] = []
    monkeypatch.setattr(kinds, "log", lines.append)
    monkeypatch.setattr(kinds, "_select_tool", lambda *a, **k: "claude-sonnet")
    monkeypatch.setattr(kinds, "ticket_worktree", lambda *a: worktree)
    monkeypatch.setattr(kinds, "claimed", lambda db, tid: claim)
    monkeypatch.setattr(kinds, "tstate", lambda *a: {})
    monkeypatch.setattr(
        kinds, "run_agent", lambda *a, **k: pytest.fail("no agent may start on this path")
    )

    kinds.process_work("db", {"id": "t-1"}, "impl-complex", {}, {})

    assert any(ln.startswith("t-1: no agent started: ") and reason in ln for ln in lines), lines
