"""A ticket job that ends without starting an agent logs why (beads-orch-ae84.6)."""

from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.component("tracker")

REPO = "csaf-toolkit"


def test_dispatch_no_agent_started_reason_is_logged(workspace):
    """A replan record in conflict leaves the ticket without a worktree: no agent, and a reason."""
    ws = workspace()
    tid = ws.bd(REPO, "create", "Impl", "-l", "role:impl-complex")["id"]
    state = ws.sys / ".orchestra" / "state.json"
    state.parent.mkdir(exist_ok=True)
    state.write_text(
        json.dumps(
            {
                "tickets": {f"{REPO}:{tid}": {"session": {"tool": "qwen"}}},
                "specs": {
                    f"{REPO}:replan/{tid}": {
                        "format": "replan",
                        "integration": True,
                        "epic": tid,
                        "conflict": ["a.py"],
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    out = ws.orch("run", "--once")

    assert f"{tid}: switching qwen" in out, out
    assert (
        f"{tid}: no agent started: no worktree (change blocked, in conflict or not ready)" in out
    ), out
    assert "starting" not in out, out
