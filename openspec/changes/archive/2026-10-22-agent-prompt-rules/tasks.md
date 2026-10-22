# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0032-agent-prompt-rules.md` with design Decisions 1–7, their rejected alternatives and the invariants paragraph. Add its line to `docs/decisions.md`.
  - Verify: the ADR follows the format of ADR-0029. It names the candidates `beads-orch-bvnd`, `beads-orch-4dnj` and `beads-orch-a3mn`, and says that only prompt text, docs and tests change, that no first line changes, and that the change is not BREAKING.

## 2. Implementer and tester prompts

- [ ] 2.1 In `src/beads_orch/prompts/worker.md`, replace the `TEST:` bullet of "Who does what" with the text of Decision 1. Add the missing-tool line of Decision 2 to "Run rules", directly after "Never install into or change packages, venvs or tools outside your worktree.".
  - Verify (unit, `tests/unit/test_prompts.py`): a parametrized test renders `worker.md` for ticket `x-1` and finds the Decision 1 sentences and the Decision 2 line with `orch-agent ask --blocks x-1 --answerer human`. `tests/unit/test_req_prompt_rules.py` passes unchanged (first line and shared run rules).
- [ ] 2.2 In `src/beads_orch/prompts/tester.md`, replace step 3 with the text of Decision 1 and add the Decision 2 line to "Run rules" at the same place as in 2.1.
  - Verify (unit): the same parametrized test covers `tester.md`. A second case asserts that no other bundled prompt contains the missing-tool line. `tests/unit/test_req_prompt_rules.py` passes unchanged.

## 3. Review prompts

- [ ] 3.1 In `src/beads_orch/prompts/reviewer.md` and `security-review.md`, add the paragraph of Decision 3 directly after the `$GATE_RESULT` paragraph.
  - Verify (unit, `tests/unit/test_prompts.py`): a parametrized test renders both prompts and finds the paragraph after "Do not run the full suite again", with `notes` and `orch-agent ask --answerer human`. The first lines are unchanged (`tests/unit/test_req_prompt_rules.py`).

## 4. Proposer and planner prompts

- [ ] 4.1 In `src/beads_orch/prompts/proposer.md`, add rule 6 of Decision 5 to "Rules".
  - Verify (unit, `tests/unit/test_prompts.py`): the rendered prompt contains the rule, including "where it saves; otherwise keep the current behaviour". `tests/unit/test_proposer_prompt.py` passes unchanged (only worker placeholders).
- [ ] 4.2 In `src/beads_orch/prompts/planner.md`, add the paragraph of Decision 6 after the `TEST:` paragraph below the ticket template.
  - Verify (unit, `tests/unit/test_prompts.py`): the rendered prompt contains the fallback and the measuring-step sentences below the ticket template. The first lines and spec-input headings are unchanged (`test_first_lines_and_spec_headings_are_unchanged`, `test_req183_d_first_line_is_the_one_the_fake_agent_matches`).

## 5. Docs and changelog

- [ ] 5.1 Apply Decision 7: one environment line each in `docs/agents/implementer.md` and `docs/agents/reviewer.md`, and one sentence in `docs/architecture.md` ("How often the full suite runs").
  - Verify: the bundled-content guard test passes (no project names in prompts). `git diff` shows that each doc gained only its line, and no other doc changed.
- [ ] 5.2 Write `changelog.d/+<ticket>.changed.md`, saying for users that the bundled implementer, tester, reviewer, security-review, proposer and planner prompts now keep agents to their ticket's tests, make them ask instead of installing missing tools, and ask for measured savings and named fallbacks.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment under "Changed".

## 6. Integration

- [ ] 6.1 Run the merge gate (`ruff check . && ruff format --check .` and the full `pytest`), including the e2e flows with the fake agent, which show that every role is still recognised. Then run `openspec validate agent-prompt-rules --strict`.
  - Verify: the gate passes (apart from failures documented as environmental in the project memory, which the gate run reports, not this change). `openspec validate agent-prompt-rules --strict` passes.

## Workflow follow-up

- Close the candidates `beads-orch-bvnd`, `beads-orch-4dnj` and `beads-orch-a3mn` when the change is merged.
- No `orch.toml` change for this repo.
- After the release, compare agent run times of the next documents-only tickets in `orch metrics` with the 38 and 25 minutes of `beads-orch-wcsz.23`, and check the agent logs of those runs for full-suite runs.
- Watch the next changes for agent runs that install packages, create a venv or poll background jobs. If one happens, file a candidate for the install guard of Decision 4. Count the `--answerer human` questions about missing tools.
- At the next test-debt or performance change, check that its proposal measures its claimed saving or uses the "otherwise keep the current behaviour" wording, and that its plan tickets name a fallback.
