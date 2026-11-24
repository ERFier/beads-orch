"""A review loop over two rounds: earlier findings in the prompt, counts in the journal."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from beads_orch.app.kinds import review

pytestmark = pytest.mark.component("dispatch")


def test_review_round_two_gets_the_earlier_findings_and_the_journal_counts_them(workspace):
    """Round 2 of a review loop: the prompt holds round 1's findings; each run journals counts."""
    ws = workspace()
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Late findings ticket",
        "-t",
        "task",
        "-l",
        "role:impl-complex",
        "--metadata",
        '{"test": "true"}',
        "-d",
        "REVIEW: changes_requested",
        "-p",
        "1",
    )["id"]
    ws.orch("run", "--max", "4")
    state = json.loads((ws.root / "sys" / ".orchestra" / "state.json").read_text("utf-8"))
    entry = state["tickets"][f"csaf-toolkit:{tid}"]
    assert entry["review_rounds"] == 2 and entry["findings_commit"]
    lines = [
        json.loads(ln)
        for ln in (ws.sys / ".orchestra" / "runs.jsonl").read_text("utf-8").splitlines()
    ]
    reviews = [ln for ln in lines if ln.get("kind") == "review" and "findings" in ln]
    assert [(r["findings"], r["late_findings"]) for r in reviews[:2]] == [(1, 0), (1, 1)]


def test_security_review_by_role_stays_round_independent_whatever_its_prompt_name(workspace):
    """A security review role with a custom prompt name gets no earlier findings in round 2.

    The fake code reviewer answers with a `late` finding only when the prompt holds the section,
    so zero late findings in every review run shows the section was never there.
    """
    extra = (
        '\n[roles.sec-custom]\nlevel = "repo"\nkind = "review"\ntool = "fake"\n'
        'prompt = "my-sec.md"\n'
    )
    ws = workspace(extra_roles=extra)
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    text = text.replace(
        'security_review_role = "security-review"', 'security_review_role = "sec-custom"'
    ).replace("[workspace]", '[workspace]\nprompts_dir = "prompts"', 1)
    toml.write_text(text, encoding="utf-8")
    # a copy of the code review prompt (the fake agent recognises roles by the first line)
    bundled = Path(review.__file__).parents[2] / "prompts" / "reviewer.md"
    prompts = ws.sys / "prompts"
    prompts.mkdir()
    (prompts / "my-sec.md").write_text(bundled.read_text("utf-8"), encoding="utf-8")
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Security ticket",
        "-t",
        "task",
        "-l",
        "role:impl-complex,security-sensitive",
        "--metadata",
        '{"test": "true"}',
        "-d",
        "REVIEW: changes_requested",
        "-p",
        "1",
    )["id"]
    ws.orch("run", "--max", "4")
    state = json.loads((ws.sys / ".orchestra" / "state.json").read_text("utf-8"))
    assert state["tickets"][f"csaf-toolkit:{tid}"]["review_rounds"] >= 2
    lines = [
        json.loads(ln)
        for ln in (ws.sys / ".orchestra" / "runs.jsonl").read_text("utf-8").splitlines()
    ]
    reviews = [ln for ln in lines if ln.get("kind") == "review" and "findings" in ln]
    assert len(reviews) >= 2 and all(r["late_findings"] == 0 for r in reviews)
