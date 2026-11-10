"""REQ-25: bundled prompts write results through `$ORCH result` and carry the shared run rules."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import beads_orch

PROMPT_DIR = Path(beads_orch.__file__).parent / "prompts"
PROMPTS = sorted(PROMPT_DIR.glob("*.md"))
SNAPSHOT_ROOT = {"planner.md", "system-planner.md", "replanner.md", "answerer.md"}

RESULT_PATH = str(Path("/tmp/req-prompt-rules").resolve() / ".orch-result.json")
RULES = {
    "foreground": "Run tests and the gate in the foreground",
    "finish": "Finish only after your result was written (`orch-agent result` succeeded, or the "
    "file at `{path}` was written).",
    "lifecycle": "Never claim, close, reopen or relabel x-1 unless this prompt tells you to.",
    "environment": "Never install into or change packages, venvs or tools outside your worktree.",
}

# Recorded with `git show <commit before the prompts ticket>:src/beads_orch/prompts/<name>`.
FIRST_LINES = {
    "answerer.md": "You answer a question an agent asked while working (level: $LEVEL, database `$REPO`). The question and the ticket it blocks are below.",
    "architecture-review.md": "You are the **architecture reviewer** of `$REPO` for ticket $TICKET. You work in your own worktree of this repo on branch `$BRANCH`. You review the whole repo against its target architecture and write nothing but the target document.",
    "architect.md": "You are the **repo architect** of `$REPO` for ticket $TICKET. You work in your own worktree of this repo on branch `$BRANCH`. Your output is decisions and specifications that later become small tickets — not production code.",
    "change-security-review.md": "You are the **change security reviewer** for change $CHANGE in repo `$REPO`. Your working directory is the worktree with the whole change, branch `$BRANCH`. You change NOTHING. Review `git diff $BASE...$BRANCH` against the change folder, the sections of `$SECURITY_DIR/` that name the change or its ids, and the ids listed in the ticket. The ticket title is `Security review of change <name> (round <n>)`; the round number tells you which review this is, and every round is a full review.",
    "constitution.md": "# $REPO Constitution",
    "openspec-input.md": "",
    "planner.md": "You are the **repo architect** of `$REPO`, refining work into tickets for this repo (ticket $TICKET). You write no production code here; plain `bd` commands act on this repo's database.",
    "replanner.md": "Ticket $TICKET in repo `$REPO` failed repeatedly; its history is below. Split it so it succeeds. You write no production code; plain `bd` commands act on this repo's database.",
    "ranker.md": "You are the **candidate ranker** of this workspace (ticket $TICKET). You rank and batch the open OpenSpec candidates below and propose housekeeping. You change NOTHING.",
    "ranker-bugs.md": "You are the **bug folder** of this workspace (ticket $TICKET). You fold open bugs into the OpenSpec candidates they belong to, group the rest and flag design-sized bugs. You change NOTHING.",
    "ranker-shortlist.md": "You are the **candidate shortlister** of this workspace (ticket $TICKET). You pick the open OpenSpec candidates that deserve a full ranking now and note how they group. You change NOTHING.",
    "merge-resolver.md": "You are the **merge resolver** for ticket $TICKET in repo `$REPO`. You work in your own worktree on branch `$BRANCH`, where a merge of the base branch into `$BASE` is in progress; you finish that merge and nothing else.",
    "proposer.md": "You are the **change proposer** of $REPO (ticket $TICKET). You write one OpenSpec change (or Spec Kit feature) for the batch of candidates in the ticket, and nothing else.",
    "reviewer.md": "You are the **code reviewer** for ticket $TICKET in repo `$REPO`. Your working directory is the worktree with the change, branch `$BRANCH`. You change NOTHING. Use `git diff $BASE...HEAD` and `git log $BASE..HEAD`.",
    "security-architect.md": "You are the **security architect** of `$REPO` for ticket $TICKET. You work in your own worktree of this repo on branch `$BRANCH`. You keep this repo's security model current. You write no production code.",
    "security-review.md": "You are the **security reviewer** for ticket $TICKET in repo `$REPO`. Your working directory is the worktree with the change, branch `$BRANCH`. You change NOTHING. Use `git diff $BASE...HEAD` and read the surrounding code.",
    "spec-delta.md": "",
    "spec-kit-input.md": "",
    "system-architect.md": "You are the **system architect** for ticket $TICKET. You work in your own worktree of the system repo `$REPO`. You define how the repos fit together; you do not change code in project repos.",
    "summary.md": "You are the **change summarizer** for $UNIT in repo `$REPO`. You write a short review summary for the human who approves the merge of `$BRANCH` into `$BASE`. You change NOTHING.",
    "system-planner.md": "You are the **system planner**. You plan work across all repos of the project and hand each repo a work package. You do not plan inside a repo (the repo architect refines work packages) and you write no code.",
    "system-security-architect.md": "You are the **system security architect** for ticket $TICKET. You work in your own worktree of the system repo `$REPO`. You own the security model *between* components; each repo's own model lives in that repo and is kept by its security architect.",
    "tester.md": "You are the **tester** for ticket $TICKET in repo `$REPO`. You work in your own worktree on branch `$BRANCH`. Follow this repo's `AGENTS.md`.",
    "worker.md": "You are an **implementer**. You work on exactly ONE ticket: $TICKET in repo `$REPO`, in your own worktree on branch `$BRANCH`. Follow this repo's `AGENTS.md`; the ticket copies the rules that matter for this change.",
}
ASK_RULE = 'If an answered question on the same point exists, name the ticket line or spec constraint that blocks it and include an option that relaxes or drops that constraint ("constraint is wrong → replan").'

HEADINGS = {
    "openspec-input.md": "## OpenSpec input",
    "spec-kit-input.md": "## Spec Kit input",
    "spec-delta.md": "## Changes since the last plan",
}


def _raw(p: Path) -> str:
    return p.read_bytes().decode("utf-8")


def _writers() -> list[Path]:
    return [p for p in PROMPTS if "$RESULT_FILE" in _raw(p) or "$ORCH result" in _raw(p)]


def test_req25_a_every_prompt_is_recorded():
    assert {p.name for p in PROMPTS} == set(FIRST_LINES)


def test_req25_a_the_writers_are_the_expected_nineteen():
    assert len(_writers()) == 19
    assert SNAPSHOT_ROOT <= {p.name for p in _writers()}


@pytest.mark.parametrize("prompt", PROMPTS, ids=lambda p: p.name)
def test_req25_b_first_lines_are_unchanged(prompt):
    raw = _raw(prompt)
    assert raw.split("\n", 1)[0] == FIRST_LINES[prompt.name]


@pytest.mark.parametrize("name", sorted(HEADINGS))
def test_req25_b_spec_headings_are_unchanged(name):
    lines = _raw(PROMPT_DIR / name).split("\n")
    assert lines[1] == HEADINGS[name]


@pytest.mark.parametrize("prompt", _writers(), ids=lambda p: p.name)
def test_req25_extra_heredocs_use_a_quoted_delimiter(prompt):
    raw = _raw(prompt)
    opened = re.findall(r"\$ORCH result\s*<<\S*", raw)
    assert opened, prompt.name
    assert all(o.endswith("<<'EOF'") for o in opened), (prompt.name, opened)
    assert "<<EOF" not in raw and '<<"EOF"' not in raw
    assert raw.count("$ORCH result") == len(opened) + raw.count("`$ORCH result`")


@pytest.mark.parametrize(
    "prompt",
    [p for p in PROMPTS if "ask --blocks" in p.read_text(encoding="utf-8")],
    ids=lambda p: p.name,
)
def test_ask_rule_in_every_prompt_with_ask(prompt):
    ask_prompts = [p for p in PROMPTS if "ask --blocks" in p.read_text(encoding="utf-8")]
    assert ASK_RULE in _raw(prompt)
    assert {p.name for p in ask_prompts} == {
        "architect.md",
        "merge-resolver.md",
        "planner.md",
        "proposer.md",
        "replanner.md",
        "security-architect.md",
        "system-architect.md",
        "system-planner.md",
        "system-security-architect.md",
        "tester.md",
        "worker.md",
    }


ID_PROMPTS = [
    "proposer.md",
    "architect.md",
    "security-architect.md",
    "system-architect.md",
    "system-security-architect.md",
    "worker.md",
    "merge-resolver.md",
]


@pytest.mark.parametrize("name", ID_PROMPTS)
def test_req291_prompts_reserve_ids_with_orch_ids(name):
    assert "$ORCH ids" in _raw(PROMPT_DIR / name)


def test_req291_openspec_input_copies_named_ids_verbatim():
    assert "copy them into the tickets verbatim" in _raw(PROMPT_DIR / "openspec-input.md")


def test_req291_merge_resolver_renumbers_only_the_merged_in_side():
    assert "renumber only that side" in _raw(PROMPT_DIR / "merge-resolver.md")


def test_req291_planner_has_no_id_rule():
    assert "$ORCH ids" not in _raw(PROMPT_DIR / "planner.md")


@pytest.mark.parametrize("name", ["worker.md", "tester.md", "proposer.md"])
def test_req419_role_marker_kept(name):
    raw = _raw(PROMPT_DIR / name)
    assert raw.split("\n", 1)[0] == FIRST_LINES[name]
    assert "`## Gate command`" in raw
