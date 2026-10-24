"""Review prompts exclude implementer state that varies between rounds."""

from __future__ import annotations

import pytest

from beads_orch import agents, kinds
from beads_orch.config import C
from tests.conftest import CONFIG, roles_toml


@pytest.fixture
def make_review_prompt(tmp_path, monkeypatch):
    ws = tmp_path / "sys"
    ws.mkdir()
    (ws / "orch.toml").write_text(
        CONFIG.replace("{plugin_files}", "[]") + roles_toml(), encoding="utf-8"
    )
    C.__init__()
    C.load(ws / "orch.toml")
    monkeypatch.setattr(agents, "q_all", lambda: [])
    monkeypatch.setattr(agents, "decisions_text", lambda db: "")
    monkeypatch.setattr(agents, "memories_text", lambda db: "")

    impl = {"id": "x-1", "title": "Fix the parser", "description": "Goal: fix it."}

    def build(name, state):
        return kinds.review_prompt(
            {"prompt": name},
            "csaf-toolkit",
            (),
            "x-1",
            impl,
            state,
            rid="x-1.r",
            branch="feature/x-1",
            base="develop",
            path=tmp_path,
        )

    return build


@pytest.mark.parametrize("name", ["reviewer.md", "security-review.md"])
def test_req210_review_prompt_is_the_same_in_every_round(make_review_prompt, name):
    last = {"command": "pytest", "commit": "abc1234def", "passed": True, "rerun": True}
    fresh = make_review_prompt(name, {"last_gate": last})
    later = make_review_prompt(
        name,
        {
            "last_gate": last,
            "findings": "- a.py:3: missing assert → add it",
            "history": ["Sent back: base conflict"],
            "review_rounds": 2,
            "sendbacks": 1,
            "attempts": 3,
        },
    )

    assert later == fresh
    assert "missing assert" not in later
    assert "Sent back: base conflict" not in later
    assert "## Findings you must address" not in later
    assert "## Earlier failed attempts" not in later
    assert "passed on rerun after a failure on abc1234" in later
    assert "# Ticket x-1: Fix the parser" in later
