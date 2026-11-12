"""Review prompts exclude implementer state that varies between rounds."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beads_orch.app import agents
from beads_orch.app.kinds import review
from beads_orch.platform.config import C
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
    monkeypatch.setattr(
        agents, "question_repo", lambda: SimpleNamespace(questions=lambda *a: iter(()))
    )
    monkeypatch.setattr(agents, "decisions_text", lambda db, ticket=None: "")
    monkeypatch.setattr(agents, "memories_text", lambda db: "")

    impl = {"id": "x-1", "title": "Fix the parser", "description": "Goal: fix it."}

    def build(name, state):
        return review.review_prompt(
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


def test_req226_merge_resolution_section_is_appended_and_equal_in_every_round(
    make_review_prompt, monkeypatch
):
    section = "## Merge resolution\n\nConflicted: a.py\nBeyond the conflict: none\n"
    plain = make_review_prompt("reviewer.md", {})
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.ticket_context_parts",
        lambda *a, **k: [agents.Part("t", "ticket", "CTX")],
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.ticket_context_parts",
        lambda *a, **k: [agents.Part("t", "ticket", "CTX")],
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.ticket_context_parts",
        lambda *a, **k: [agents.Part("t", "ticket", "CTX")],
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.ticket_context_parts",
        lambda *a, **k: [agents.Part("t", "ticket", "CTX")],
    )
    with_none = make_review_prompt("reviewer.md", {})

    def build(state):
        return review.review_prompt(
            {"prompt": "reviewer.md"},
            "csaf-toolkit",
            (),
            "x-1",
            {"id": "x-1"},
            state,
            rid="x-1.r",
            branch="b",
            base="develop",
            path=".",
            merge_resolution=section,
        )

    assert build({}) == build({"findings": "- x", "review_rounds": 2, "attempts": 3})
    assert build({}).endswith("CTX\n\n" + section)
    assert with_none.endswith("CTX") and "## Merge resolution" not in plain
