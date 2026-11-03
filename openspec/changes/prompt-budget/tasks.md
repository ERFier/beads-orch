# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-524 to REQ-532;
- ADR number ADR-0107;
- risk R-205.

Where the tests go:
- **Unit:** the estimate, the budget, the caps and their configuration errors, every cut side, the marker, fence balancing, the total stage and the core check. Also: the prompt parts of the five kinds, the tool skip with stubbed state, the flaky summary with a stubbed `bd`, the journal field, and the prompts-show values. All of these run in-process.
- **Integration:** `orch prompts show --ticket` through the fake `bd`, and a flaky gate rerun that writes the summary.
- **e2e:** one flow, with the fake agent, in which a ticket whose core exceeds every budget goes to needs-human without the agent starting. No lower tier shows that the loop never starts the agent.

No test may call a real model or a real `bd`. No existing test is weakened or removed. Requirement tests are named `test_req<n>_…`.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0107-prompt-budget.md` and the security docs.
  - The ADR records:
    - design Decisions 1–10 with their rejected alternatives, the invariants, R-205 and the migration;
    - the observations of the proposal's Why (the 2026-11-01 `beads-orch-24n4` argv failure with 230 510 bytes of notes, the user goal of a low start context, the measured sizes of 1 639 start prompts);
    - that no saving is claimed beyond the cut of oversized parts;
    - the candidate `beads-orch-sk7v`, REQ-524 to REQ-532 and the two modified capabilities.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0107` and the areas `agents` and `prompts`.
  - Security docs:
    - `docs/security/threat-model.md`: a section `## prompt budget (ADR-0107)`. It covers the cut of untrusted parts inside their sections, the orch-formatted marker and fence, and the flaky summary that writes parsed ticket values back into notes only.
    - `docs/security/security-requirements.md`: index lines for REQ-524 to REQ-532, as `<capability>: <requirement name>`.
    - `docs/security/risk-register.md`: R-205, "a prompt cut hides text an agent needs or blurs the boundary between untrusted text and orch's headings", with the mitigations of design "Risks".
  - Files: `docs/adr/0107-prompt-budget.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`, `docs/security/risk-register.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Budget

- [ ] 2.1 Add the keys `context_tokens`, `prompt_share_pct` and `prompt_caps` (REQ-524, the configuration part of REQ-526, design Decisions 1 and 3).
  - `confkeys.py`:
    - `tools.*.context_tokens`, class `exec`;
    - `general.prompt_share_pct`, class `policy`;
    - `repos.*.prompt_caps.<kind>` for the nine kinds, class `policy`, with the defaults of design Decision 3.
  - `config.py`: range checks with errors naming the tool or repo and the key, an unknown kind in `prompt_caps` as an error, and the reload keeping the previous configuration.
  - Files: `src/beads_orch/confkeys.py`, `src/beads_orch/config.py`, `tests/unit/test_prompt_budget_config.py` (new).
  - Verify (unit): "Window out of range", "Share out of range on reload" and "Defaults" as `test_req524_…`, and "Unknown cap kind" as `test_req526_…`. The layered-config catalog tests still pass with the new keys.
  - Gate: `python -m pytest -q tests/unit/test_prompt_budget_config.py tests/unit/test_req_layered_catalog.py tests/unit/test_config_tiers.py`

- [ ] 2.2 Estimate, cut and fit (REQ-525, REQ-526 cut, REQ-527, REQ-528 total stage, design Decisions 2, 4 and 5).
  - `src/beads_orch/budget.py` (new, stdlib only):
    - `estimate(text)` and `budget_of(tool)`;
    - `caps_of(db)`;
    - the keep side and the `where` of each kind;
    - `cut(part, cap, where)`: whole lines, the heading kept, the marker under the heading, the UTF-8 boundary, fence balancing;
    - `fit(parts, budget)`: returns the fitted parts, the cut kinds and the core size, or an over-budget result. It uses the fixed order of design Decision 5 and never cuts `role-prompt`, `ticket`, `gate-command` or `earlier-attempt`.
  - Files: `src/beads_orch/budget.py`, `tests/unit/test_prompt_budget.py` (new).
  - Verify (unit):
    - "Budget of a large window", "Non-ASCII text" and "Same inputs, same prompt" as `test_req525_…`;
    - "Oversized ticket notes", "Findings keep the newest note" and "Part under its cap" on synthetic parts as `test_req526_…`;
    - every scenario of REQ-527 as `test_req527_…`;
    - "Small window" as `test_req528_…`;
    - a growth check that `fit` on 230 KB of notes stays linear (an input ten times larger takes at most twenty times the CPU time).
  - Gate: `python -m pytest -q tests/unit/test_prompt_budget.py`

- [ ] 2.3 Fit the prompts of the five kinds and refuse an oversized core (REQ-525 scope, REQ-528 refusal, design Decisions 5 and 7).
  - `kinds.py`:
    - `work_prompt_parts` and `meta_prompt_parts` take the tool and return `fit`'s parts;
    - new `review_prompt_parts` and `answer_prompt_parts`, whose unfitted text equals today's review and answer prompt byte for byte;
    - each `_process_*` sends the fitted concatenation, or, when the core does not fit, calls `needs_human` with the reason of REQ-528 without starting the agent and without counting an attempt.
  - `agents.py`: no change to the part kinds or to the order of the parts.
  - Files: `src/beads_orch/kinds.py`, `src/beads_orch/agents.py` (only if a helper must move), `tests/unit/test_prompt_parts.py`, `tests/unit/test_review_prompt.py`.
  - Verify (unit):
    - the existing REQ-332 tests pass unchanged for prompts under the budget;
    - a test per kind shows the unfitted review and answer texts equal today's;
    - "Core over the budget" and "Not an environment failure" with a stubbed `run_agent` that must not be called, as `test_req528_…`.
  - Gate: `python -m pytest -q tests/unit/test_prompt_parts.py tests/unit/test_review_prompt.py tests/integration/test_decisions_prompt.py`

- [ ] 2.4 Skip tools whose budget cannot hold the core (REQ-529, design Decision 6).
  - `kinds._select_tool` takes the ticket's core size, built with the run-time placeholders literal as `orch prompts show` does. A tool whose budget is smaller counts as unavailable for this ticket. The log line of a switch names `budget`.
  - When no tool of the role fits, `_select_tool` returns a reason, and the caller sets the needs-human reason of REQ-528, naming the tool with the largest budget.
  - Paused fitting tools keep the waiting behaviour. Derived lists and review floors are unchanged among the fitting tools.
  - Files: `src/beads_orch/kinds.py`, `tests/unit/test_tool_selection.py`.
  - Verify (unit, with stubbed state and tools): every scenario of REQ-529 as `test_req529_…`. The existing tool-selection and model-tiers tests pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_tool_selection.py tests/integration/test_tiers.py`

- [ ] 2.5 Rewrite the flaky-test notes as a summary (REQ-530, design Decision 8).
  - `beads.flaky_note`:
    - reads the ticket's notes and parses the summary lines and the legacy raw entries with strict patterns;
    - updates the counts, and writes the summary with `bd update <id> --notes <text>` as one argument;
    - keeps at most 50 test lines, with `… and <n> more tests`;
    - keeps the newest tail only, at most 2 000 bytes, in a fence.
  - Update `FLAKY_DESC` to say that orch rewrites the notes and that people comment instead.
  - Files: `src/beads_orch/beads.py`, `tests/unit/test_flaky_summary.py` (new), `tests/integration/test_req_gate_flaky.py`.
  - Verify (unit, `bd` stubbed): every scenario of REQ-530 as `test_req530_…`. (integration): the existing flaky gate tests pass, with their notes assertion adapted to the summary form and asserting the same facts (ticket, gate command, test ids, tail).
  - Gate: `python -m pytest -q tests/unit/test_flaky_summary.py tests/integration/test_req_gate_flaky.py`

## 3. Show and record

- [ ] 3.1 Show sizes, cuts and the budget in `orch prompts show` (REQ-531, design Decision 9).
  - `cli.py`: `--tool`, and the tool chosen as in REQ-531 without consulting pauses. The text output shows the header sizes and the last budget line. The JSON output gets `bytes`, `tokens`, `cut` and `budget`. A tool that is not one of the role's tools exits 2.
  - Files: `src/beads_orch/cli.py`, `tests/unit/test_prompt_show.py`, `tests/integration/test_prompt_show_cli.py`.
  - Verify (unit): "JSON fields", "Tool not of the role" and "Same cut as the run" as `test_req531_…`. (integration): "Cut notes shown" through the fake `bd`, as `test_req531_…`. The existing prompt-show tests pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_prompt_show.py tests/unit/test_prompt_show_security.py tests/integration/test_prompt_show_cli.py`

- [ ] 3.2 Record the start prompt in the journal (REQ-532, design Decision 9).
  - `agents._journal_run` writes `prompt` from what `kinds` passes through `run_agent`. `orch metrics` keeps ignoring the field.
  - Files: `src/beads_orch/agents.py`, `src/beads_orch/kinds.py`, `tests/unit/test_req_run_journal_agents.py`.
  - Verify (unit): "Run with cut notes" as `test_req532_…`. (integration, existing): "Older lines" is covered by `tests/integration/test_req_metrics.py` passing unchanged.
  - Gate: `python -m pytest -q tests/unit/test_req_run_journal_agents.py tests/integration/test_req_metrics.py`

## 4. Loop, docs and changelog

- [ ] 4.1 Show the refusal end to end (REQ-528, REQ-529).
  - `tests/e2e/test_prompt_budget.py` (new):
    - a workspace with the fake `bd` and the fake agent;
    - one role with one tool at `context_tokens = 8000`;
    - a work ticket whose description alone exceeds that budget.
  - Assert: after `orch run --once`, the ticket is needs-human with the reason of REQ-528, the fake agent left no call record, and the attempt count is 0.
  - Files: `tests/e2e/test_prompt_budget.py`.
  - Verify (e2e): the test passes. `tests/e2e/test_req_tool_selection.py` and `tests/e2e/test_req_gate_flaky.py` pass unchanged.
  - Gate: `python -m pytest -q tests/e2e/test_prompt_budget.py tests/e2e/test_req_tool_selection.py tests/e2e/test_req_gate_flaky.py`

- [ ] 4.2 Update the docs and the changelog.
  - `docs/architecture.md`, "Agent contract": a subsection on the prompt budget, covering the estimate, the budget, the caps, the cut order, the marker, the refusal and the tool skip.
  - `docs/extending.md`: the part kinds a prompt override and a plugin see, and the caps that apply to them.
  - `docs/reference/configuration.md` and `docs/reference/prompts.md`: regenerated for the new keys.
  - `src/beads_orch/templates/orch.toml` and `orch-workspace.toml`: a commented `context_tokens` example under a tool, and `prompt_share_pct` under `[general]`.
  - Fragments:
    - `changelog.d/+prompt-budget.added.md`: "`[tools.<name>] context_tokens`, `[general] prompt_share_pct` and `[repos.<db>.prompt_caps]` set a start-prompt budget per run; `orch prompts show` shows part sizes, cuts and the budget; agent journal lines record the start prompt size."
    - `changelog.d/+prompt-budget.changed.md`: "Agent prompts are cut to a budget derived from the tool's context window, with a marker per cut part. A ticket whose core does not fit any tool of its role goes to needs-human before the start. The flaky-test ticket's notes are rewritten as a per-test summary."
  - Files: the docs, the templates and the fragments above.
  - Verify (unit/integration): the docs-site, docs-reference and workspace-template checks pass. After the repo's gate setup, `towncrier build --draft --version 0.0.0` shows both fragments.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_reference.py tests/integration/test_workspace_template.py`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, then `openspec validate prompt-budget --strict`.
  - Check that every scenario of the delta specs has a test named in tasks 2–4. Check that prompts under the budget are unchanged byte for byte (REQ-332 tests), and that `{prompt}` is still one argv element in every strategy.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - Gate: `openspec validate prompt-budget --strict`

## Workflow follow-up

- After the release, set `context_tokens` on this repo's tools in `orch.toml` from each model's documented window (`claude-haiku`, `claude-sonnet`, `claude-opus`, `claude-opus-readonly`, `codex`, `codex-terra`, `codex-luna`, `qwen`). Check with `orch config show` and `orch prompts show --ticket <id> --tool <tool>` for one work ticket per tool.
- After two weeks of runs, compare the journal's `prompt.tokens` with `usage.input` per tool and kind. Report the distribution and how many runs had `prompt.cut` non-empty, and per kind which parts. Tune `prompt_share_pct` or the `prompt_caps` defaults from that data, through a candidate if a default changes.
- Check that the next flaky gate rewrote the notes of `beads-orch-24n4` into the summary, and that `orch prompts show --ticket beads-orch-24n4` shows the ticket under its budget.
- File a candidate to bring the rank prompt under the budget. Its measured median is 108 957 bytes, which is far above the default budget.
