"""Bundled prompts: shared run rules, results through `orch-agent result`, fixed first lines."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

import beads_orch
from beads_orch.agents import render
from beads_orch.config import C

PROMPTS = sorted((Path(beads_orch.__file__).parent / "prompts").glob("*.md"))
RULES = [
    "Run tests and the gate in the foreground, never as a background command, and do not end "
    "your turn while waiting for background work.",
    "Finish only after your result was written (`orch-agent result` succeeded, or the file at "
    "`{path}` was written).",
    "Never claim, close, reopen or relabel x-1 unless this prompt tells you to.",
    "Never install into or change packages, venvs or tools outside your worktree.",
]
RESULT_PATH = str(Path("/tmp/prompt-rules").resolve() / ".orch-result.json")
FALLBACK = (
    f"If you cannot run shell commands, write the same JSON object with your file-writing tool "
    f"directly to `{RESULT_PATH}` instead (no temporary copies elsewhere), and finish after the "
    f"file is written."
)
SNAPSHOT_ROOT = {"planner.md", "system-planner.md", "replanner.md", "answerer.md"}
HEADINGS = {
    "openspec-input.md": "## OpenSpec input",
    "spec-kit-input.md": "## Spec Kit input",
    "spec-delta.md": "## Changes since the last plan",
}
FIRST_LINES = {
    "answerer.md": "You answer a question an agent asked while working (level: $LEVEL, "
    "database `$REPO`). The question and the ticket it blocks are below.",
    "architect.md": "You are the **repo architect** of `$REPO` for ticket $TICKET. You work in "
    "your own worktree of this repo on branch `$BRANCH`. Your output is decisions and "
    "specifications that later become small tickets — not production code.",
    "constitution.md": "# $REPO Constitution",
    "openspec-input.md": "",
    "planner.md": "You are the **repo architect** of `$REPO`, refining work into tickets for "
    "this repo (ticket $TICKET). You write no production code here; plain `bd` commands act "
    "on this repo's database.",
    "replanner.md": "Ticket $TICKET in repo `$REPO` failed repeatedly; its history is below. "
    "Split it so it succeeds. You write no production code; plain `bd` commands act on this "
    "repo's database.",
    "reviewer.md": "You are the **code reviewer** for ticket $TICKET in repo `$REPO`. Your "
    "working directory is the worktree with the change, branch `$BRANCH`. You change NOTHING. "
    "Use `git diff $BASE...HEAD` and `git log $BASE..HEAD`.",
    "security-architect.md": "You are the **security architect** of `$REPO` for ticket $TICKET. "
    "You work in your own worktree of this repo on branch `$BRANCH`. You keep this repo's "
    "security model current. You write no production code.",
    "security-review.md": "You are the **security reviewer** for ticket $TICKET in repo `$REPO`. "
    "Your working directory is the worktree with the change, branch `$BRANCH`. You change "
    "NOTHING. Use `git diff $BASE...HEAD` and read the surrounding code.",
    "spec-delta.md": "",
    "spec-kit-input.md": "",
    "system-architect.md": "You are the **system architect** for ticket $TICKET. You work in "
    "your own worktree of the system repo `$REPO`. You define how the repos fit together; you "
    "do not change code in project repos.",
    "system-planner.md": "You are the **system planner**. You plan work across all repos of the "
    "project and hand each repo a work package. You do not plan inside a repo (the repo "
    "architect refines work packages) and you write no code.",
    "system-security-architect.md": "You are the **system security architect** for ticket "
    "$TICKET. You work in your own worktree of the system repo `$REPO`. You own the security "
    "model *between* components; each repo's own model lives in that repo and is kept by its "
    "security architect.",
    "tester.md": "You are the **tester** for ticket $TICKET in repo `$REPO`. You work in your own "
    "worktree on branch `$BRANCH`. Follow this repo's `AGENTS.md`.",
    "worker.md": "You are an **implementer**. You work on exactly ONE ticket: $TICKET in repo "
    "`$REPO`, in your own worktree on branch `$BRANCH`. Follow this repo's `AGENTS.md`; the "
    "ticket copies the rules that matter for this change.",
}


def _load(ws):
    C.__init__()
    C.load(ws.sys / "orch.toml")


def _raw(p):
    return p.read_text(encoding="utf-8")


def test_the_recorded_prompts_are_the_bundled_ones():
    assert {p.name for p in PROMPTS} == set(FIRST_LINES)


@pytest.mark.parametrize("prompt", PROMPTS, ids=lambda p: p.name)
def test_result_writing_prompts_carry_the_rules(workspace, prompt):
    _load(workspace())
    raw = _raw(prompt)
    rendered = render(
        {"prompt": prompt.name}, "csaf-toolkit", TICKET="x-1", RESULT_PATH=RESULT_PATH
    )
    writes = "$RESULT_FILE" in raw or "$ORCH result" in raw
    assert "$RESULT_FILE" not in raw
    if not writes:
        assert prompt.name not in SNAPSHOT_ROOT
        return
    assert "orch-agent result <<'EOF'" in rendered
    assert RESULT_PATH in rendered
    assert "file-writing tool" in rendered
    assert "$RESULT_PATH" not in rendered
    if prompt.name == "answerer.md":
        lead = f"file-writing tool to `{RESULT_PATH}`"
        assert rendered.index(lead) < rendered.index("orch-agent result <<'EOF'")
    else:
        assert FALLBACK in rendered
        assert rendered.index("orch-agent result <<'EOF'") < rendered.index(FALLBACK)
    assert rendered.count("## Run rules") == 1
    for rule in RULES:
        assert f"- {rule.format(path=RESULT_PATH)}\n" in rendered, (prompt.name, rule)
    assert rendered.index("## Run rules") < rendered.index("orch-agent result <<'EOF'")
    assert "fix the JSON and run it again; finish only after it succeeded." in rendered
    assert "cd " not in "".join(re.findall(r".*orch-agent result <<.*", rendered)), prompt.name


def test_no_prompt_keeps_the_snapshot_cd_workaround():
    assert not [p.name for p in PROMPTS if 'cd "$SNAPSHOT"' in _raw(p)]


def test_every_result_writing_role_is_covered():
    writers = {p.name for p in PROMPTS if "$ORCH result" in _raw(p)}
    assert len(writers) == 12
    assert SNAPSHOT_ROOT <= writers


def test_the_delta_prompt_supersedes_changed_tickets():
    raw = _raw(PROMPTS[0].parent / "spec-delta.md")
    assert "bd supersede <old id> --with <new id>" in raw
    assert 'bd close <id> --reason "Withdrawn:' in raw


@pytest.mark.parametrize("prompt", PROMPTS, ids=lambda p: p.name)
def test_first_lines_and_spec_headings_are_unchanged(prompt):
    raw = _raw(prompt)
    first = raw.splitlines()[0] if raw else ""
    assert first == FIRST_LINES[prompt.name]
    if prompt.name in HEADINGS:
        assert HEADINGS[prompt.name] in raw


def test_the_answerer_result_carries_status_done(workspace):
    _load(workspace())
    rendered = render(
        {"prompt": "answerer.md"}, "csaf-toolkit", TICKET="x-1", RESULT_PATH=RESULT_PATH
    )
    assert '{"status": "done",' in rendered
    assert 'status` is always "done"' in rendered


FREE_TEXT_OPTIONS = ("--question", "--context", "--option", "--suggest", "--title", "--details")
STDIN_KEYS = {"ask": {"question", "context", "option", "suggest"}, "backlog": {"title", "details"}}
CALL = re.compile(r"orch-agent (ask|backlog)\b(.*)")


@pytest.mark.parametrize("prompt", PROMPTS, ids=lambda p: p.name)
def test_prompts_free_text_on_stdin(workspace, prompt):
    _load(workspace())
    rendered = render({"prompt": prompt.name}, "csaf-toolkit", TICKET="x-1")
    lines = rendered.splitlines()
    calls = 0
    for n, line in enumerate(lines):
        m = CALL.search(line)
        if not m:
            continue
        calls += 1
        for opt in FREE_TEXT_OPTIONS:
            assert opt not in line[m.start() :], (prompt.name, opt)
        assert line.rstrip().endswith("<<'EOF'"), (prompt.name, line)
        body = []
        for nxt in lines[n + 1 :]:
            if nxt.strip() == "EOF":
                break
            body.append(nxt.strip())
        obj = json.loads("\n".join(body))
        assert set(obj) <= STDIN_KEYS[m.group(1)], (prompt.name, obj)
    if calls:
        assert "<<'EOF'" in rendered


def _planner(ws, gate_setup):
    _load(ws)
    repo = C.repos["csaf-toolkit"]
    repo["test_command"] = "pytest"
    if gate_setup:
        repo["gate_setup"] = gate_setup
    else:
        repo.pop("gate_setup", None)
    return render({"prompt": "planner.md"}, "csaf-toolkit", TICKET="x-1")


def test_the_overview_shows_setup_and_gate_separately(workspace):
    ws = workspace()
    assert "setup `. .venv/bin/activate`, gate `pytest`" in _planner(ws, ". .venv/bin/activate")
    assert "setup `" not in _planner(ws, "")


def test_the_planner_writes_test_lines_as_selections(workspace):
    rendered = _planner(workspace(), "")
    assert "TEST: <tests to run for this ticket, e.g. pytest tests/test_x.py;" in rendered
    assert "such as `AGENTS.md`" in rendered
    assert "A ticket that only changes documents has no `TEST:` line." in rendered
    replanner = render({"prompt": "replanner.md"}, "csaf-toolkit", TICKET="x-1")
    assert "documents-only tickets have none" in replanner


def test_planner_and_replanner_first_lines_are_hard_coded():
    planner = _raw(PROMPTS[0].parent / "planner.md").splitlines()[0]
    replanner = _raw(PROMPTS[0].parent / "replanner.md").splitlines()[0]
    assert planner == (
        "You are the **repo architect** of `$REPO`, refining work into tickets for this repo "
        "(ticket $TICKET). You write no production code here; plain `bd` commands act on this "
        "repo's database."
    )
    assert replanner == (
        "Ticket $TICKET in repo `$REPO` failed repeatedly; its history is below. "
        "Split it so it succeeds. You write no production code; plain `bd` commands act on "
        "this repo's database."
    )


def test_the_replanner_does_not_make_the_original_depend_on_its_sub_tickets(workspace):
    _load(workspace())
    rendered = render({"prompt": "replanner.md"}, "csaf-toolkit", TICKET="x-1")
    assert "bd dep add x-1" not in rendered
    assert "bd dep add <later> <earlier>" in rendered


@pytest.mark.parametrize("name", ["openspec-input.md", "spec-kit-input.md"])
def test_input_prompts_state_the_spec_tasks_grammar(workspace, name):
    _load(workspace())
    rendered = render({"prompt": name}, "csaf-toolkit", TICKET="x-1")
    assert "none (" in rendered
    assert "human-task" in rendered


def test_no_bundled_prompt_adds_the_change_label():
    for p in PROMPTS:
        assert "bd label add change:" not in p.read_text()


def test_gate_result_wordings():
    from beads_orch.gitops import gate_result

    sha = "abc1234" + "d" * 33
    ok = {"command": "pytest tests/test_a.py", "commit": sha, "passed": True, "rerun": False}
    out = gate_result({"last_gate": ok})
    assert "`pytest tests/test_a.py`" in out and "abc1234" in out and "passed" in out
    assert "d" * 8 not in out
    assert "rerun" not in out
    rerun = gate_result({"last_gate": ok | {"rerun": True}})
    assert "passed on rerun after a failure on abc1234" in rerun
    assert "flaky-tests ticket" in rerun
    none = "No acceptance gate ran for this ticket"
    no_rerun = {k: v for k, v in ok.items() if k != "rerun"}
    no_passed = {k: v for k, v in ok.items() if k != "passed"}
    for st in (
        {},
        {"last_gate": "x"},
        {"last_gate": no_rerun},
        {"last_gate": no_passed},
        {"last_gate": ok | {"passed": False}},
        {"last_gate": ok | {"passed": False, "commit": ""}},
        {"last_gate": ok | {"commit": ""}},
        {"last_gate": ok | {"rerun": "yes"}},
        {"last_gate": ok | {"command": ""}},
    ):
        assert gate_result(st).startswith(none)


def test_note_gate_commit_fills_last_gate(tmp_path):
    import subprocess

    from beads_orch.gitops import note_gate_commit

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@x",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "m",
        ],
        cwd=tmp_path,
        check=True,
    )
    st = {"last_gate": {"command": "c", "commit": "", "passed": True, "rerun": False}}
    note_gate_commit(st, str(tmp_path))
    assert len(st["last_gate"]["commit"]) == 40
    failed = {"last_gate": {"command": "c", "commit": "", "passed": False, "rerun": False}}
    note_gate_commit(failed, str(tmp_path))
    assert failed["last_gate"]["commit"] == ""


def test_gate_result_is_substituted_in_one_pass(workspace):
    ws = workspace()
    _load(ws)
    from beads_orch.gitops import gate_result

    last = {"command": "pytest $TICKET $ORCH", "commit": "a" * 40, "passed": True, "rerun": False}
    out = render(
        {"prompt": "reviewer.md"},
        "csaf-toolkit",
        TICKET="x-1",
        GATE_RESULT=gate_result({"last_gate": last}),
    )
    assert "`pytest $TICKET $ORCH`" in out  # the result text is not expanded again
    C.prompts_override = None
    custom = ws.sys / "custom.md"
    custom.write_text("Gate: $GATE_RESULT / $TICKET", encoding="utf-8")
    text = render(
        {"prompt": str(custom)},
        "csaf-toolkit",
        TICKET="x-1",
        GATE_RESULT=gate_result({"last_gate": last}),
    )
    assert "pytest $TICKET $ORCH" in text and text.endswith(" / x-1")
    plain = ws.sys / "plain.md"
    plain.write_text("No placeholder $TICKET", encoding="utf-8")
    a = render({"prompt": str(plain)}, "csaf-toolkit", TICKET="x-1")
    b = render({"prompt": str(plain)}, "csaf-toolkit", TICKET="x-1", GATE_RESULT="zzz")
    assert a == b


@pytest.mark.parametrize("name", ["reviewer.md", "security-review.md"])
def test_review_prompts_show_the_gate_result_and_do_not_rerun_it(workspace, name):
    ws = workspace()
    _load(ws)
    result = "Acceptance gate: `pytest` passed on abc1234."
    out = render({"prompt": name}, "csaf-toolkit", TICKET="x-1", GATE_RESULT=result)
    assert result in out
    assert "Run the repo's gate yourself" not in out
    assert "a test you can make fail is a blocking finding" in out
    assert "Run single tests only when you need evidence" in out


MERGE_RULE = (
    "- If `git status` shows a merge in progress, resolve it before any other work: edit the "
    "conflicted files, remove the conflict markers and `git add` them. Do not commit and do "
    "not abort the merge; orch concludes it.\n"
)


@pytest.mark.parametrize("name", ["worker.md", "tester.md"])
def test_worker_and_tester_carry_the_base_merge_rule(workspace, name):
    _load(workspace())
    rendered = render({"prompt": name}, "csaf-toolkit", TICKET="x-1", RESULT_PATH=RESULT_PATH)
    assert rendered.count(MERGE_RULE) == 1
    assert "## Run rules\n" + MERGE_RULE in rendered
    assert _raw(next(p for p in PROMPTS if p.name == name)).splitlines()[0] == FIRST_LINES[name]
