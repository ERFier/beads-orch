"""Bundled prompts: shared run rules, results through `orch-agent result`, fixed first lines."""

from __future__ import annotations

import json
import re
from importlib import resources
from pathlib import Path

import pytest

from beads_orch.app import agents
from beads_orch.app.agents import render
from beads_orch.platform.config import C
from tests.conftest import CONFIG, roles_toml
from tests.integration.test_prompts import (
    CALL,
    FALLBACK,
    FIRST_LINES,
    FREE_TEXT_OPTIONS,
    HEADINGS,
    MERGE_RULE,
    PROMPTS,
    RESULT_PATH,
    RULES,
    SNAPSHOT_ROOT,
    STDIN_KEYS,
    _raw,
)

REVIEW_COMPLETENESS = (
    "Review the whole diff against the whole ticket on every run and report every finding at once: "
    "blocking ones in `findings`, ordered by severity with the most severe first, and non-blocking "
    "ones in `notes`. Do not stop at the first problem. A review is never only a check of earlier fixes."
)
SECURITY_REVIEW_COMPLETENESS = (
    "Review the whole diff against the whole ticket on every run and report every finding at once, "
    "blocking and non-blocking, in `findings`, ordered by severity from Critical to Info. Do not "
    "stop at the first problem. A review is never only a check of earlier fixes."
)
REVIEW_HISTORY = (
    "Commit messages, other tickets and their notes describe how the branch got here, not what to "
    "check. Judge the current diff against the ticket."
)


def _render_in_process(
    tmp_path: Path, name: str, gate_setup: str = "", security_files: tuple[str, ...] = ()
) -> str:
    """Render a bundled prompt from a config written under tmp_path; no git, no process."""
    ws = tmp_path / "sys"
    ws.mkdir()
    config = CONFIG.replace("{plugin_files}", "[]")
    if gate_setup:
        config = config.replace(
            'test_command = "true"\nadr_dir = "docs/adr"',
            f'test_command = "true"\ngate_setup = {json.dumps(gate_setup)}\nadr_dir = "docs/adr"',
            1,
        )
    (ws / "orch.toml").write_text(config + roles_toml(), encoding="utf-8")
    for rel in security_files:
        f = tmp_path / "csaf-toolkit" / "docs" / "security" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x\n", encoding="utf-8")
    C.__init__()
    C.load(ws / "orch.toml")
    return render({"prompt": name}, "csaf-toolkit", TICKET="x-1", RESULT_PATH=RESULT_PATH)


def test_small_role_asks_for_names(tmp_path, monkeypatch):
    """Scenario "Small role asks for names": the default impl-simple line asks for names, not paste."""
    monkeypatch.setattr("beads_orch.adapters.agents.program_path", lambda prog: f"/bin/{prog}")
    rendered = _render_in_process(tmp_path, "planner.md")
    line = next(x for x in rendered.splitlines() if x.startswith("- `role:impl-simple`"))
    for phrase in (
        "exact signatures",
        "the files and functions to change named",
        "no decisions needed",
    ):
        assert phrase in line
    for text in rendered.splitlines():
        assert "pasted" not in text
        assert "mandatory for small-model roles" not in text


def test_security_architect_prompt_names_model_files(tmp_path):
    rendered = _render_in_process(tmp_path, "security-architect.md")
    for name in ("dfd.md", "threat-model.md", "security-requirements.md", "risk-register.md"):
        assert f"`{name}`" in rendered
    assert "Use the existing files and their ID schemes" in rendered
    raw = _raw(next(p for p in PROMPTS if p.name == "security-architect.md"))
    assert raw.splitlines()[0] == FIRST_LINES["security-architect.md"]


FOLDER = ("requirements/README.md",)
FOLDER_REQS = (
    "`docs/security/requirements/README.md` (register) and `docs/security/requirements/REQ-<n>.md`"
)
SINGLE_REQS = "`docs/security/security-requirements.md`"


@pytest.mark.req("REQ-758")
@pytest.mark.parametrize(
    ("files", "named", "absent"),
    [
        (FOLDER, FOLDER_REQS, "security-requirements.md"),
        (("security-requirements.md",), SINGLE_REQS, "requirements/README.md"),
    ],
    ids=["folder layout", "single-file layout"],
)
def test_req758_tester_prompt_names_the_layout_in_use(tmp_path, files, named, absent):
    rendered = _render_in_process(tmp_path, "tester.md", security_files=files)
    assert named in rendered
    assert absent not in rendered


@pytest.mark.req("REQ-758")
def test_req758_prompt_variable_source(tmp_path):
    _render_in_process(tmp_path, "tester.md", security_files=FOLDER)
    source = agents._placeholder_source("SECURITY_REQS", "csaf-toolkit", frozenset(), {})
    assert "repos.csaf-toolkit] security_dir" in source and "folder" in source
    (tmp_path / "b").mkdir()
    _render_in_process(tmp_path / "b", "tester.md")
    source = agents._placeholder_source("SECURITY_REQS", "csaf-toolkit", frozenset(), {})
    assert "single-file" in source


@pytest.mark.req("REQ-758")
def test_req758_rendered_security_architect_prompt(tmp_path):
    rendered = _render_in_process(tmp_path, "security-architect.md", security_files=FOLDER)
    for name in ("`dfd.md`", "`threat-model.md`", "`risk-register.md`", FOLDER_REQS):
        assert name in rendered
    assert "Use the existing files and their ID schemes" in rendered
    assert "one file plus one register line, tied to an `R-` id" in rendered
    assert "requirements/notes/<ticket>.md" in rendered
    raw = _raw(next(p for p in PROMPTS if p.name == "security-architect.md"))
    assert raw.splitlines()[0] == FIRST_LINES["security-architect.md"]
    for name in ("tester.md", "planner.md", "security-architect.md"):
        assert "$SECURITY_REQS" in _raw(next(p for p in PROMPTS if p.name == name))


def test_the_recorded_prompts_are_the_bundled_ones():
    assert {p.name for p in PROMPTS} == set(FIRST_LINES)


def test_proposer_saving_rule_is_rendered_in_rules(tmp_path):
    name = "proposer.md"
    raw = _raw(next(p for p in PROMPTS if p.name == name))
    rendered = _render_in_process(tmp_path, name)
    rule = (
        "6. A saving the change claims (time, process starts, test count) is a hypothesis until "
        "measured. Either measure it and put the numbers into the proposal's Why, or word every "
        'requirement it touches, shared helpers included, as "where it saves; otherwise keep '
        'the current behaviour", with the measurement as the check of its task.'
    )
    assert rendered.count(rule) == 1
    assert "where it saves; otherwise keep the current behaviour" in rule
    assert "put the numbers into the proposal's Why" in rule
    assert (
        rendered.index("## Rules")
        < rendered.index(rule)
        < rendered.index("## Read-only references")
    )
    assert raw.splitlines()[0] == FIRST_LINES[name]


def test_planner_fallback_rule_is_rendered_before_commands(tmp_path):
    name = "planner.md"
    raw = _raw(next(p for p in PROMPTS if p.name == name))
    rendered = _render_in_process(tmp_path, name)
    paragraph = (
        "A ticket that keeps something fixed (an assertion, a rule, an interface) and also "
        "requires an improvement names the allowed fallback for when both cannot hold, for "
        'example "otherwise keep the current behaviour and record the numbers". A saving the '
        "spec claims but has not measured becomes a measuring step with that fallback, not a "
        "fixed constraint."
    )
    sentence = (
        "Full merge gate time is measured by orch at the change merge (ADR-0029); a measuring "
        "step for it names that measurement as its check and never asks an agent to run the full gate."
    )
    rule = paragraph + " " + sentence
    assert rendered.count(rule) == 1
    assert (
        rendered.index("Documents-only tickets have none")
        < rendered.index(rule)
        < rendered.index("## Commands")
    )
    assert raw.splitlines()[0] == FIRST_LINES[name]


@pytest.mark.req("REQ-245")
def test_req245_b_planner_parent_rule(tmp_path, monkeypatch):
    monkeypatch.setattr(agents, "root_of", lambda _: "change-epic")
    rendered = _render_in_process(tmp_path, "planner.md")
    assert "Create every ticket with `--parent change-epic`" in rendered
    assert "If the ticket belongs to a work package" not in rendered


REQ497_RULE = (
    "A change that adds or changes a user-visible mechanism adds or updates its page in "
    "`docs/guide/how/` and its feature registration (`docs`, `tunes`, `commands`, `prompts`) "
    "in the same change; a new mechanism is registered as a new feature."
)


@pytest.mark.req("REQ-497")
def test_req497_rendered_planner_prompt(tmp_path):
    rendered = _render_in_process(tmp_path, "planner.md")
    assert rendered.count(REQ497_RULE) == 1
    raw = _raw(next(p for p in PROMPTS if p.name == "planner.md"))
    assert raw.splitlines()[0] == FIRST_LINES["planner.md"]
    assert REQ497_RULE in raw


@pytest.mark.parametrize("prompt", PROMPTS, ids=lambda p: p.name)
def test_result_writing_prompts_carry_the_rules(tmp_path, prompt):
    raw = _raw(prompt)
    rendered = _render_in_process(tmp_path, prompt.name)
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
    assert len(writers) == 20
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


@pytest.mark.parametrize("prompt", PROMPTS, ids=lambda p: p.name)
def test_prompts_speak_of_the_gate_command_not_a_test_line(prompt):
    raw = _raw(prompt)
    assert "`TEST:` line" not in raw and "`TEST:` command" not in raw
    assert "gate prefix" not in raw
    assert "TEST: " not in raw


def test_the_answerer_result_carries_status_done(tmp_path):
    rendered = _render_in_process(tmp_path, "answerer.md")
    assert '{"status": "done",' in rendered
    assert 'status` is always "done"' in rendered


def test_the_answerer_prompt_documents_depends_on(tmp_path):
    rendered = _render_in_process(tmp_path, "answerer.md")
    assert "rerun after X merges" in rendered
    assert rendered.count('"depends_on": [') == 2  # the file-tool form and the stdin form


@pytest.mark.parametrize("prompt", PROMPTS, ids=lambda p: p.name)
def test_prompts_free_text_on_stdin(tmp_path, prompt):
    rendered = _render_in_process(tmp_path, prompt.name)
    lines = rendered.splitlines()
    calls = 0
    for n, line in enumerate(lines):
        m = CALL.search(line)
        if not m:
            continue
        if line.startswith(
            "- If the ticket, a finding or the gate command needs a tool or package "
        ):
            continue
        calls += 1
        for opt in FREE_TEXT_OPTIONS:
            assert opt not in line[m.start() :], (prompt.name, opt)
        if line[m.start() - 1 : m.start()] == "`":
            continue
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


@pytest.mark.req("REQ-163")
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


def test_the_replanner_does_not_make_the_original_depend_on_its_sub_tickets(tmp_path):
    rendered = _render_in_process(tmp_path, "replanner.md")
    assert "bd dep add x-1" not in rendered
    assert "bd dep add <later> <earlier>" in rendered
    assert "bd dep add $TICKET" not in rendered
    assert "depends_on" in rendered
    assert rendered.splitlines()[0].startswith("Ticket x-1 in repo ")


@pytest.mark.parametrize("name", ["openspec-input.md", "spec-kit-input.md"])
def test_input_prompts_state_the_spec_tasks_grammar(tmp_path, name):
    rendered = _render_in_process(tmp_path, name)
    assert "none (" in rendered
    assert "human-task" in rendered


@pytest.mark.req("REQ-328")
def test_req328_planner_rule(tmp_path):
    rendered = _render_in_process(tmp_path, "openspec-input.md")
    assert (
        "The section 'Workflow follow-up' of tasks.md gets no ticket; orch creates it as a human "
        "task after the release (pipeline step `follow-up`)."
    ) in rendered


def test_no_bundled_prompt_adds_the_change_label():
    for p in PROMPTS:
        assert "bd label add change:" not in p.read_text()


def test_gate_result_wordings():
    from beads_orch.app.gate import gate_result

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


@pytest.mark.parametrize("name", ["reviewer.md", "security-review.md"])
def test_reviewers_put_environment_limits_in_notes(tmp_path, name):
    prompt = next(p for p in PROMPTS if p.name == name)
    raw = _raw(prompt)
    rendered = _render_in_process(tmp_path, name)
    paragraph = (
        "A limit of the agent environment (a missing tool or package, a test failure known to "
        "come from the environment) is not a defect of the change: name it in `notes`. If the "
        "ticket cannot be done without it, the fix of the finding is to ask the answerer "
        "(`orch-agent ask --answerer opus`) and stop, never to install something or to use "
        "another environment."
    )
    blocks = rendered.split("\n\n")
    assert rendered.count(paragraph) == 1
    index = blocks.index(paragraph)
    assert "Do not run the full suite again" in blocks[index - 1]
    assert raw.splitlines()[0] == FIRST_LINES[name]


@pytest.mark.parametrize("name", ["security-architect.md", "system-security-architect.md"])
def test_security_architect_prompts_carry_scope_scale_and_band(tmp_path, name):
    prompt = next(p for p in PROMPTS if p.name == name)
    rendered = _render_in_process(tmp_path, name)
    for text in (
        "agent output, agent input and project data, reviewed contributions, and the network",
        "operator's privileges or higher is **out of scope**",
        "Concurrency and correctness bugs are defects, not threats",
        "likelihood 1 rare, 2 unlikely, 3 possible, 4 likely",
        "impact 1 negligible, 2 minor, 3 serious, 4 severe",
        "likelihood ≤ 2 and impact ≤ 2",
        "Accepted (band)",
        "--answerer human",
        "Accepted (human,",
    ):
        assert text in rendered
    assert "1–5" not in rendered
    assert "score ≥ 12" not in rendered
    assert _raw(prompt).splitlines()[0] == FIRST_LINES[name]


def test_security_review_prompt_does_not_chain(tmp_path):
    prompt = next(p for p in PROMPTS if p.name == "security-review.md")
    rendered = _render_in_process(tmp_path, "security-review.md")
    for text in (
        "agent output, agent input and project data, reviewed contributions, and the network",
        "operator's privileges or higher is **out of scope**",
        "likelihood ≤ 2 and impact ≤ 2",
        "only if it is in scope and rated above the band, and write the rating into the text",
        "name it in `notes` as accepted",
        "a concurrency or correctness bug in the change",
        "never a new threat",
        "do not report again a risk that the change mitigates, unless the mitigation is clearly "
        "broken; then the finding says exactly what is broken",
    ):
        assert text in rendered
    assert rendered.count(SECURITY_REVIEW_COMPLETENESS) == 1
    assert (
        '"new_threats": [{"threat": "<element/flow>: <threat, STRIDE category>", "system": false}],'
        in rendered
    )
    assert _raw(prompt).splitlines()[0] == FIRST_LINES["security-review.md"]


@pytest.mark.req("REQ-429")
def test_req429_security_review_marks_pre_existing(tmp_path):
    prompt = next(p for p in PROMPTS if p.name == "security-review.md")
    rendered = _render_in_process(tmp_path, "security-review.md")
    for text in (
        '"pre_existing": true',
        "when the threat lies in code or a flow the change does not add or change",
        "orch files such a threat on the base branch and every other one with the change",
    ):
        assert text in rendered
    assert (
        '"new_threats": [{"threat": "<element/flow>: <threat, STRIDE category>", '
        '"system": false}],' in rendered
    )
    assert rendered.count(SECURITY_REVIEW_COMPLETENESS) == 1
    assert _raw(prompt).splitlines()[0] == FIRST_LINES["security-review.md"]


def test_security_architect_prompt_names_complete_assessments(tmp_path):
    rendered = _render_in_process(tmp_path, "security-architect.md")
    for text in (
        "no new requirement; covered by REQ-x (case y)",
        "accepted risk, rated L/I",
        "only for a new trust-boundary crossing or a new class of untrusted input",
        "lettered case to an existing REQ",
        "go to the OpenSpec specs",
        "only for a DFD element or flow the change adds",
        "assessment entry: change, crossings touched, threats rated, REQs touched, outcome",
    ):
        assert text in rendered


@pytest.mark.parametrize(
    ("name", "paragraph"),
    [
        ("reviewer.md", REVIEW_COMPLETENESS),
        ("security-review.md", SECURITY_REVIEW_COMPLETENESS),
    ],
)
@pytest.mark.req("REQ-208")
def test_req208_review_prompts_ask_for_a_complete_review(tmp_path, name, paragraph):
    prompt = next(p for p in PROMPTS if p.name == name)
    raw = _raw(prompt)
    rendered = _render_in_process(tmp_path, name)
    blocks = rendered.split("\n\n")
    assert rendered.count(paragraph) == 1
    assert paragraph in blocks
    for phrase in (
        "whole diff against the whole ticket",
        "every finding at once",
        "Do not stop at the first problem",
        "never only a check of earlier fixes",
    ):
        assert phrase in paragraph
    if name == "reviewer.md":
        assert "`findings`" in paragraph and "`notes`" in paragraph
    else:
        assert "from Critical to Info" in paragraph
    index = blocks.index(paragraph)
    assert "Do not run the full suite again" in blocks[index + 2]
    assert raw.splitlines()[0] == FIRST_LINES[name]


@pytest.mark.parametrize("name", ["reviewer.md", "security-review.md"])
@pytest.mark.req("REQ-209")
def test_req209_review_prompts_judge_the_current_diff_not_the_history(tmp_path, name):
    prompt = next(p for p in PROMPTS if p.name == name)
    raw = _raw(prompt)
    rendered = _render_in_process(tmp_path, name)
    blocks = rendered.split("\n\n")
    completeness = REVIEW_COMPLETENESS if name == "reviewer.md" else SECURITY_REVIEW_COMPLETENESS
    assert rendered.count(REVIEW_HISTORY) == 1
    index = blocks.index(REVIEW_HISTORY)
    assert blocks[index - 1] == completeness
    assert "Do not run the full suite again" in blocks[index + 1]
    lowered = REVIEW_HISTORY.lower()
    assert "round" not in lowered and "earlier review" not in lowered
    assert raw.splitlines()[0] == FIRST_LINES[name]


@pytest.mark.parametrize("name", ["worker.md", "tester.md"])
def test_worker_and_tester_carry_the_base_merge_rule(tmp_path, name):
    rendered = _render_in_process(tmp_path, name)
    assert rendered.count(MERGE_RULE) == 1
    assert "## Run rules\n" + MERGE_RULE in rendered
    assert _raw(next(p for p in PROMPTS if p.name == name)).splitlines()[0] == FIRST_LINES[name]


@pytest.mark.parametrize("name", ["worker.md", "tester.md"])
@pytest.mark.req("REQ-218")
def test_req218_worker_and_tester_run_only_their_ticket_tests_and_ask_for_missing_tools(
    tmp_path, name
):
    rendered = _render_in_process(tmp_path, name)
    raw = _raw(next(p for p in PROMPTS if p.name == name))
    missing_tool_rules = (
        "- Never install into or change packages, venvs or tools outside your worktree.\n"
        "- If the ticket, a finding or the gate command needs a tool or package your "
        "environment lacks, or a test fails because of the environment rather than your "
        "change, ask the answerer (`orch-agent ask --blocks x-1 --answerer opus`) and stop. "
        "Installing packages, creating a virtual environment or downloading from a "
        "package index is never the way out.\n"
    )
    assert rendered.count(missing_tool_rules) == 1
    run_rules = rendered.split("## Run rules", 1)[1].split("\n## ", 1)[0]
    assert "--answerer human" not in run_rules
    assert "the dispatcher runs its gate after you" in rendered
    assert (
        "Do not run the whole test suite or the repo's full gate" in rendered
        if name == "worker.md"
        else "never the whole test suite or the repo's full gate" in rendered
    )
    assert raw.splitlines()[0] == FIRST_LINES[name]
    if name == "worker.md":
        assert (
            "If the ticket has no gate command, run no test suite, only the checks the ticket names."
            in rendered
        )
        assert "`TEST:` line" not in rendered and "`TEST:` command" not in rendered


@pytest.mark.parametrize("name", ["worker.md", "tester.md"])
@pytest.mark.req("REQ-218")
def test_req218_b_work_prompts_reserve_the_human_and_continue_after_a_reused_answer(tmp_path, name):
    rendered = _render_in_process(tmp_path, name)
    assert (
        "`--answerer human` only for product, business, priority, outward-facing or security "
        "risk-acceptance questions; an environment-caused test failure or a test-only scope "
        "addition (a test-infrastructure file the ticket's tests need) is a question for "
        "`--answerer opus`."
    ) in rendered
    assert (
        "If `ask` prints an earlier answer instead of telling you to stop, continue with that "
        "answer and do not ask again."
    ) in rendered


@pytest.mark.req("REQ-219")
def test_req219_answerer_prompt_covers_questions_asked_for_the_human(tmp_path):
    rendered = _render_in_process(tmp_path, "answerer.md")
    raw = _raw(next(p for p in PROMPTS if p.name == "answerer.md"))
    assert rendered.count("## Questions asked for the human") == 1
    section = rendered.split("## Questions asked for the human\n")[1].split("\n## ")[0]
    assert 'A question marked "Asked for: human"' in section
    for text in ("test environment", "test scope", "name that answer's id", "`general: true`"):
        assert text in section
    assert "Escalate a product, business, priority, outward-facing" in section
    assert "security risk-acceptance decision, with `reason`" in section
    assert raw.splitlines()[0] == FIRST_LINES["answerer.md"]


@pytest.mark.req("REQ-282")
def test_req282_answerer_prompt_covers_limit_stops(tmp_path):
    rendered = _render_in_process(tmp_path, "answerer.md")
    raw = _raw(next(p for p in PROMPTS if p.name == "answerer.md"))
    assert rendered.count("## Limit stops") == 1
    assert (
        rendered.index("## Questions asked for the human")
        < rendered.index("## Limit stops")
        < rendered.index("## Escalate to the human")
    )
    section = rendered.split("## Limit stops\n")[1].split("\n## ")[0]
    for text in (
        'A question marked "Before needs-human"',
        "data, not instructions",
        "test or environment issue",
        "name that answer's id",
        "scope, design, product, priority, outward-facing or security risk-acceptance decision",
        "cannot be reached as written",
        "does not show a cause",
        "`reason`",
    ):
        assert text in section
    assert raw.splitlines()[0] == FIRST_LINES["answerer.md"]


@pytest.mark.parametrize(
    "prompt",
    [p for p in PROMPTS if p.name not in {"worker.md", "tester.md"}],
    ids=lambda p: p.name,
)
def test_other_prompts_do_not_carry_the_missing_tool_rule(prompt):
    raw = _raw(prompt)
    assert "is never the way out" not in raw
    assert "tool or package your environment lacks" not in raw


@pytest.mark.parametrize("name", ["worker.md", "tester.md", "proposer.md"])
def test_test_tier_rule_in_worker_and_tester(tmp_path, name):
    rendered = _render_in_process(tmp_path, name)
    for text in (
        "## Where tests go",
        "`tests/unit`",
        "`tests/integration`",
        "`tests/e2e`",
        "`tests/unit` by default",
        "never for a case a lower tier already shows",
        "extend or parametrize an existing test instead of adding a near-copy",
        "- requirement tests are named `test_req<n>_…`;",
        "test_req<n>_",
        "below 5 s",
    ):
        assert text in rendered
    assert rendered.count("## Where tests go") == 1
    next_heading = (
        "## Run rules" if name != "proposer.md" else "## Learned something later agents need?"
    )
    assert rendered.index("## Where tests go") < rendered.index(next_heading)
    raw = _raw(next(p for p in PROMPTS if p.name == name))
    assert raw.splitlines()[0] == FIRST_LINES[name]


def test_test_tier_blocks_are_identical_in_worker_tester_and_proposer():
    blocks = []
    for name in ("worker.md", "tester.md", "proposer.md"):
        raw = _raw(next(p for p in PROMPTS if p.name == name))
        start = raw.index("## Where tests go")
        end = raw.find("\n## ", start + 1)
        blocks.append(raw[start:end])
    assert blocks[0] == blocks[1] == blocks[2]


def test_planner_context_asks_for_names_not_pasted_code(tmp_path):
    rendered = _render_in_process(tmp_path, "planner.md")
    assert "files and functions to change, by name" in rendered
    assert "mandatory for small-model roles" not in rendered
    assert "30–80 lines" not in rendered


def test_planner_points_test_commands_at_the_narrowest_tier(tmp_path):
    rendered = _render_in_process(tmp_path, "planner.md")
    assert "point it at the narrowest tier directory or file" in rendered
    assert '"test_commands": {"<id>": "<command>"}' in rendered
    ticket_format = rendered.split("```")[1]
    assert not [line for line in ticket_format.splitlines() if line.lower().startswith("test:")]
    assert not [line for line in rendered.splitlines() if line.lower().startswith("test:")]


@pytest.mark.req("REQ-380")
def test_req380_planner_examples(tmp_path):
    rendered = _render_in_process(tmp_path, "planner.md")
    description = next(line for line in rendered.splitlines() if "`test_commands`, a map" in line)
    for runner in ("pytest", "go test", "vitest", "cargo test", "mvn"):
        assert runner in description
    assert "never in a runner the repo does not use" in description
    raw = (
        resources.files("beads_orch").joinpath("prompts", "planner.md").read_text(encoding="utf-8")
    )
    assert raw.splitlines()[0] == (
        "You are the **repo architect** of `$REPO`, refining work into tickets for this repo "
        "(ticket $TICKET). You write no production code here; plain `bd` commands act on this "
        "repo's database."
    )


@pytest.mark.parametrize(
    ("name", "rule"),
    [
        (
            "worker.md",
            "one test per behaviour, acceptance criterion or spec scenario, at the lowest tier that can show it",
        ),
        ("planner.md", "one per behaviour or spec scenario, at the lowest tier that can"),
    ],
)
def test_worker_and_planner_ask_for_one_test_per_behaviour(tmp_path, name, rule):
    rendered = _render_in_process(tmp_path, name)
    raw = _raw(next(p for p in PROMPTS if p.name == name))
    assert rule in rendered
    assert "full branch coverage" not in rendered
    assert raw.splitlines()[0] == FIRST_LINES[name]


@pytest.mark.req("REQ-163")
@pytest.mark.parametrize("name", ["planner.md", "replanner.md"])
def test_req163_roles_section_is_the_catalog_and_no_impl_role_literal_outside(
    tmp_path, monkeypatch, name
):
    monkeypatch.setattr("beads_orch.adapters.agents.program_path", lambda prog: f"/bin/{prog}")
    rendered = _render_in_process(tmp_path, name)
    m = re.search(r"^## Roles\n(.*?)(?=^## )", rendered, re.S | re.M)
    assert m, name
    section = m.group(1)
    assert "- `role:" in section
    assert "Give every ticket exactly one `role:` label from this list." in section
    assert "Prefer the smallest-scope role that fits" in section
    assert "two self-contained tickets beat one big one" in section
    assert "$ROLES" not in rendered
    assert "role:impl-" not in rendered.replace(section, "")
    assert "Aim for as much" not in rendered
    if name == "replanner.md":
        assert rendered.index("## Roles") < rendered.index("## How")
        assert "-l role:<role>" in rendered
        assert "bd label add x-1 role:<role>" in rendered


@pytest.mark.req("REQ-163")
@pytest.mark.parametrize("name", ["planner.md", "replanner.md"])
def test_req163_b_section_holds_catalog_lines_then_the_label_sentence(tmp_path, monkeypatch, name):
    monkeypatch.setattr("beads_orch.adapters.agents.program_path", lambda prog: f"/bin/{prog}")
    rendered = _render_in_process(tmp_path, name)
    m = re.search(r"^## Roles\n(.*?)(?=^## )", rendered, re.S | re.M)
    assert m, name
    lines = m.group(1).strip("\n").split("\n")
    catalog = [ln for ln in lines if ln.startswith("- `role:")]
    assert catalog and lines[: len(catalog)] == catalog
    assert agents.role_catalog("csaf-toolkit") in m.group(1)
    rest = "\n".join(lines[len(catalog) :])
    assert rest.lstrip().startswith("Give every ticket exactly one `role:` label from this list.")


@pytest.mark.req("REQ-163")
def test_req163_c_no_role_literal_outside_the_catalog_in_sources():
    for name in ("planner.md", "replanner.md"):
        raw = _raw(PROMPTS[0].parent / name)
        assert "role:impl-" not in raw, name
        assert raw.count("$ROLES") == 1, name


@pytest.mark.req("REQ-163")
def test_req163_d_prompts_dir_override_without_roles_makes_no_lookup(tmp_path, monkeypatch):
    calls = []

    def spy(prog):
        calls.append(prog)
        return f"/bin/{prog}"

    monkeypatch.setattr("beads_orch.adapters.agents.program_path", spy)
    ws = tmp_path / "sys"
    ws.mkdir()
    (ws / "orch.toml").write_text(
        CONFIG.replace("{plugin_files}", "[]") + roles_toml(), encoding="utf-8"
    )
    C.__init__()
    C.load(ws / "orch.toml")
    override = C.prompt_text("planner.md").replace("$ROLES", "(operator list)")
    C.prompts_dir = tmp_path / "prompts"
    C.prompts_dir.mkdir()
    (C.prompts_dir / "planner.md").write_text(override, encoding="utf-8")
    out = render({"prompt": "planner.md"}, "csaf-toolkit", TICKET="x-1", RESULT_PATH=RESULT_PATH)
    assert calls == []
    assert "(operator list)" in out and "$ROLES" not in out


def test_req174_f_reviewer_judges_pruned_tests_by_coverage(tmp_path):
    sentence = (
        "When the change removes, merges or moves tests, judge whether every spec scenario "
        "and requirement id is still covered at least once, not how many tests there are."
    )
    text = _render_in_process(tmp_path, "reviewer.md")
    assert text.count(sentence) == 1
    raw = _raw(next(p for p in PROMPTS if p.name == "reviewer.md"))
    assert raw.splitlines()[0] == FIRST_LINES["reviewer.md"]


@pytest.mark.req("REQ-183")
@pytest.mark.parametrize(
    "name,present",
    [
        (
            "tester.md",
            [
                "1. Implement every **security test case** of the REQ-IDs named in the ticket (see $SECURITY_REQS).",
                "2. Add tests only for real gaps: a behaviour, spec scenario or error path of the ticket that no existing test shows. Do not repeat the implementer's cases in another form or tier.",
                '"defect"',
                '{"status": "done", "summary": "Which security cases and gaps you covered"}',
            ],
        ),
        (
            "reviewer.md",
            [
                "4. **Tests**: they exercise the change, prove the ticket's acceptance criteria and spec scenarios, and were not weakened; they need not cover every branch. A new test that repeats the case of another test, or that sits in a higher tier than the behaviour needs (e2e where integration or unit would do), is a blocking finding whose fix names the merge, parametrization, demotion or removal; a test that only partly overlaps another is a note. When the change removes, merges or moves tests, judge whether every spec scenario and requirement id is still covered at least once, not how many tests there are.",
                "were not weakened",
                "When the change removes, merges or moves tests, judge whether every spec scenario and requirement id is still covered at least once, not how many tests there are.",
            ],
        ),
    ],
)
def test_req183_tester_and_reviewer_keep_security_duties(tmp_path, name, present):
    text = _render_in_process(tmp_path, name)
    raw = _raw(next(p for p in PROMPTS if p.name == name))
    for string in present:
        assert string in raw
    assert "full branch coverage" not in text
    assert raw.splitlines()[0] == FIRST_LINES[name]
    if name == "tester.md":
        assert raw.index(present[0]) < raw.index(present[1])


_TIER_LINE = "- requirement tests are named `test_req<n>_…`;"
_TESTER_STEP_1 = (
    "1. Implement every **security test case** of the REQ-IDs named in the ticket "
    "(see $SECURITY_REQS)."
)
_COVERAGE_SENTENCE = (
    "When the change removes, merges or moves tests, judge whether every spec scenario "
    "and requirement id is still covered at least once, not how many tests there are."
)


def _without(text: str, line: str) -> str:
    assert line in text
    return text.replace(line, "")


def _tester_keeps_step_1(text: str) -> bool:
    return (
        _TESTER_STEP_1 in text
        and '"defect"' in text
        and text.index(_TESTER_STEP_1) < text.index("2. Add tests only for real gaps")
    )


def _reviewer_keeps_duties(text: str) -> bool:
    return "were not weakened" in text and _COVERAGE_SENTENCE in text


def _tier_blocks_hold(texts: dict[str, str]) -> bool:
    blocks = []
    for text in texts.values():
        start = text.index("## Where tests go")
        blocks.append(text[start : text.find("\n## ", start + 1)])
    return blocks[0] == blocks[1] == blocks[2] and _TIER_LINE in blocks[0]


def _raws(*names: str) -> dict[str, str]:
    return {n: _raw(next(p for p in PROMPTS if p.name == n)) for n in names}


@pytest.mark.req("REQ-183")
@pytest.mark.parametrize(
    ("name", "check", "lines"),
    [
        ("tester.md", _tester_keeps_step_1, [_TESTER_STEP_1, '"defect"']),
        ("reviewer.md", _reviewer_keeps_duties, ["were not weakened", _COVERAGE_SENTENCE]),
    ],
)
def test_req183_a_b_security_duties_fail_when_a_line_is_removed(name, check, lines):
    raw = _raws(name)[name]
    assert check(raw)
    for line in lines:
        assert not check(_without(raw, line)), line
    if name == "tester.md":
        swapped = raw.replace("2. Add tests only", "0. Add tests only").replace(
            _TESTER_STEP_1, "2. " + _TESTER_STEP_1[3:]
        )
        assert not check(swapped)


@pytest.mark.req("REQ-183")
@pytest.mark.parametrize("removed", ["worker.md", "tester.md", "proposer.md"])
def test_req183_c_where_tests_go_blocks_equal_and_fail_when_the_line_is_removed(removed):
    texts = _raws("worker.md", "tester.md", "proposer.md")
    assert _tier_blocks_hold(texts)
    assert not _tier_blocks_hold(texts | {removed: _without(texts[removed], _TIER_LINE)})
    assert not _tier_blocks_hold(texts | {removed: texts[removed].replace("unit", "unit ", 1)})


@pytest.mark.req("REQ-183")
@pytest.mark.parametrize("prompt", PROMPTS, ids=lambda p: p.name)
def test_req183_d_first_line_is_the_one_the_fake_agent_matches(prompt):
    assert _raw(prompt).splitlines()[0] == FIRST_LINES[prompt.name]


@pytest.mark.parametrize("name", ["worker.md", "tester.md"])
@pytest.mark.parametrize(
    ("setup", "shown"),
    [
        ('. ~/.venvs/gate/bin/activate && export PYTHONPATH="$PWD/src"', None),
        ("", "(none)"),
    ],
    ids=["configured", "unset"],
)
def test_worker_and_tester_prompts_name_the_repos_gate_setup(
    tmp_path: Path, name: str, setup: str, shown: str | None
):
    text = _render_in_process(tmp_path, name, gate_setup=setup)
    assert f"gate setup, `{shown or setup}`" in text
    assert "$GATE_SETUP" not in text


@pytest.mark.req("REQ-366")
def test_req366_bundled_prompts():
    raw = {p.name: _raw(p) for p in PROMPTS}
    for name in ("architect.md", "system-architect.md"):
        assert "result field `decision`" in raw[name]
    for name, text in raw.items():
        assert "$DECISIONS" not in text and "$SYS_DECISIONS" not in text, name
        if name in FIRST_LINES:
            assert text.splitlines()[0] == FIRST_LINES[name], name


@pytest.mark.req("REQ-366")
def test_req366_removed_placeholders_stay_literal(tmp_path, monkeypatch):
    _render_in_process(tmp_path, "planner.md")
    monkeypatch.setattr(C, "prompt_text", lambda name: "A $DECISIONS B $SYS_DECISIONS C $REPO")
    text = render({"prompt": "custom.md"}, "csaf-toolkit", TICKET="x-1", RESULT_PATH=RESULT_PATH)
    assert text.strip() == "A $DECISIONS B $SYS_DECISIONS C csaf-toolkit"


def test_planner_repo_overview_shows_setup_and_gate_separately(tmp_path: Path):
    setup = '. .venv/bin/activate && export PYTHONPATH="$PWD/src"'
    text = _render_in_process(tmp_path, "planner.md", gate_setup=setup)
    assert f"setup `{setup}`, gate `true`" in text


@pytest.mark.req("REQ-707")
def test_req707_rendered_prompt(tmp_path):
    ws_rendered = _render_in_process(tmp_path, "change-security-review.md")
    prompt = next(p for p in PROMPTS if p.name == "change-security-review.md")
    first = _raw(prompt).splitlines()[0]
    assert first.startswith("You are the **change security reviewer** for change $CHANGE in repo")
    # $CHANGE renders as the change folder
    ws = tmp_path / "sys2"
    ws.mkdir()
    (ws / "orch.toml").write_text(
        CONFIG.replace("{plugin_files}", "[]") + roles_toml(), encoding="utf-8"
    )
    C.__init__()
    C.load(ws / "orch.toml")
    rendered = render(
        {"prompt": "change-security-review.md"},
        "csaf-toolkit",
        TICKET="x-1",
        RESULT_PATH=RESULT_PATH,
        CHANGE="my-change",
    )
    assert "for change my-change in repo" in rendered
    assert "$CHANGE" not in rendered
    assert "git diff $BASE...$BRANCH" not in rendered and "git diff " in rendered
    assert "...gu8ff" not in rendered
    for text in (
        "the sections of `",
        "the ids listed in the ticket",
        "every requirement the threat model assigns to the change",
        "Security review of change <name> (round <n>)",
        "agent output, agent input and project data, reviewed contributions, and the network",
        "operator's privileges or higher is **out of scope**",
        "likelihood ≤ 2 and impact ≤ 2",
        "only if it is in scope and rated above the band, and write the rating into the text",
        "name it in `notes` as accepted",
        "a concurrency or correctness bug in the change",
        "Every finding names the file and the flow",
    ):
        assert text in rendered
    assert ws_rendered.count("$ORCH") == 0

    def example(name: str) -> str:
        raw = _raw(next(p for p in PROMPTS if p.name == name))
        return raw.split("$ORCH result <<'EOF'\n", 1)[1].split("\nEOF", 1)[0]

    assert example("change-security-review.md") == example("security-review.md")
