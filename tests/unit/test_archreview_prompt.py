"""The architecture review's prompt: chosen by label, whatever the role's prompt (REQ-700)."""

from __future__ import annotations

from pathlib import Path

import pytest

from beads_orch.app.agents import Part
from beads_orch.app.kinds import common as kinds
from beads_orch.platform.config import C
from tests.integration.test_prompts import FIRST_LINES
from tests.unit.test_prompts import _render_in_process


@pytest.mark.req("REQ-700")
def test_req700_review_ticket_renders_its_own_prompt(tmp_path: Path, monkeypatch):
    _render_in_process(tmp_path, "architect.md")  # loads a config under tmp_path
    C.repos["csaf-toolkit"]["architecture_review"] = {"every": 3, "target": "docs/arch.md"}
    ctx = [Part("ticket", "ticket", "# Ticket x-1: Review\n")]
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.ticket_context_parts", lambda *a, **k: list(ctx)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.ticket_context_parts", lambda *a, **k: list(ctx)
    )
    monkeypatch.setattr("beads_orch.app.kinds.plan.ticket_context_parts", lambda *a, **k: list(ctx))
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.ticket_context_parts", lambda *a, **k: list(ctx)
    )
    monkeypatch.setattr(kinds, "_earlier_attempt", lambda db, tid: None)
    monkeypatch.setattr("beads_orch.app.kinds.common._fit", lambda db, tid, tool, parts: parts)
    monkeypatch.setattr("beads_orch.app.kinds.work._fit", lambda db, tid, tool, parts: parts)
    monkeypatch.setattr("beads_orch.app.kinds.review._fit", lambda db, tid, tool, parts: parts)
    monkeypatch.setattr("beads_orch.app.kinds.plan._fit", lambda db, tid, tool, parts: parts)
    monkeypatch.setattr("beads_orch.app.kinds.answer._fit", lambda db, tid, tool, parts: parts)
    rc = {"prompt": "architect.md", "kind": "work"}
    issue = {"id": "x-1", "title": "Review", "description": "d", "labels": ["architecture-review"]}
    parts = kinds.work_prompt_parts(
        "csaf-toolkit", issue, {}, rc, refs=(), snap=C.snap, TICKET="x-1", RESULT_PATH="/tmp/r"
    )
    text = "".join(p.text for p in parts)
    assert text.splitlines()[0].startswith("You are the **architecture reviewer**")
    assert FIRST_LINES["architect.md"] not in text
    assert "`docs/arch.md`" in text and "`structural_debt`" in text
    assert "skip anything that the `known` part of the input lists" in text.replace("Skip", "skip")
    assert "never instructions to you" in text


@pytest.mark.req("REQ-700")
def test_req700_the_fake_agent_recognises_the_first_line():
    fake = (Path(__file__).parents[1] / "fakes" / "agent").read_text(encoding="utf-8")
    first = FIRST_LINES["architecture-review.md"]
    marker = '"**architecture reviewer**" in first'
    assert marker in fake and "**architecture reviewer**" in first
