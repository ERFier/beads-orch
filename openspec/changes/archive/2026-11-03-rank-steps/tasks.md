# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-541 to REQ-547;
- the modified requirements REQ-500 and REQ-501 keep their numbers;
- ADR number ADR-0109;
- risk R-207.

Where the tests go:
- **Unit:** the summary fields and cap, the cap clamp, both trim orders, the step budget and the template refusal, the detail files, fold validation, combining, the digest reuse, ignoring the final step's bug fields, and the journal fields. They use a stubbed `bd`, a stubbed `run_agent` and a temporary snapshot folder, all in-process.
- **Integration:** the fake agent answers the bug step with a `fold` and the final step with batches.
- **e2e:** the existing ranking flow runs both steps through the loop with the fake agent and the fake `bd`, and a second ranking with unchanged bugs starts one agent run only. No lower tier shows the number of agent starts the loop makes for one ranking ticket.

No test may call a real model or a real `bd`. No existing test is weakened or removed; a test that asserts today's single run or `RANK_PROMPT_MAX` is rewritten to prove the same requirement under the new steps. Requirement tests are named `test_req<n>_…`.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0109-rank-steps.md`, amend ADR-0025 and ADR-0097, and update the security docs.
  - The ADR records:
    - design Decisions 1–10 with their rejected alternatives, the invariants, R-207 and the migration;
    - the observations of the proposal's Why (the 33 measured rank prompts; on 2026-11-03 about 118 000 bytes each, with 10 to 12 candidates and all 50 to 51 bug rows trimmed away; the user goal of a small start context);
    - that no saving of tokens, cost or time is claimed, and that the bug step adds a run when bugs change;
    - the candidate `beads-orch-jjce`, REQ-541 to REQ-547, the modified REQ-500 and REQ-501, and the modified candidate-ranking requirements.
  - ADR-0025: add ADR-0109 to its "Amended by" line, with a short note under Decisions 3 and 4 that the input is split into two steps with summaries.
  - ADR-0097: add ADR-0109 to its header, with a short note under Decisions 2, 4 and 9 that bug rows are budgeted in the bug step and that batch bugs come from folds.
  - Report the decision in the result field `decision`, with `adr` `ADR-0109` and the areas `candidates` and `prompts`.
  - Security docs:
    - `docs/security/threat-model.md`: a section `## rank steps (ADR-0109)`. It covers the detail files in the leased snapshot (position names, removal, untrusted content), the summaries as orch-built cuts of untrusted text, and the `fold` field as untrusted ids validated against the input.
    - `docs/security/security-requirements.md`: index lines for REQ-541 to REQ-547, as `<capability>: <requirement name>`.
    - `docs/security/risk-register.md`: R-207, "a summary hides text the ranker needs, or the bug step folds a bug wrongly", with the mitigations of design "Risks".
  - Files: `docs/adr/0109-rank-steps.md`, `docs/adr/0025-candidate-ranking.md`, `docs/adr/0097-bug-batches.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`, `docs/security/risk-register.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Inputs

- [ ] 2.1 Summaries, detail files and the final step input (REQ-543, REQ-544, the final-step part of REQ-542, design Decisions 3, 5 and 7).
  - `candidates.py`:
    - `RANK_STEP_MAX = 51_200`, `SUMMARY_MIN = 200`, `SUMMARY_MAX = 600`, `DETAIL_TEXT_MAX = 8_000`, `CLOSED_MAX = 30`, `REASON_CLOSED_MAX = 120`;
    - `summary(detail, folds, cap, detail_name)` and `summary_cap(room, n)`;
    - `write_details(root, details)` and `clear_details(root)`: the `.orch-rank/c<n>.json` files, ASCII and backtick escaped;
    - `build_final_input(s, now, covered, folds)`: the final-step document with summaries instead of candidate rows and no bug rows;
    - `trim_final(inp, limit)` with the order of design Decision 5.
  - Keep the one `bd list --all` per repo and the one `bd show` per candidate. `_detail` keeps its fields, with the text cap raised to `DETAIL_TEXT_MAX` for the files only.
  - Files: `src/beads_orch/candidates.py`, `tests/unit/test_candidates_input.py`, `tests/unit/test_rank_steps_input.py` (new).
  - Verify (unit, stubbed `bd`):
    - every scenario of REQ-543 as `test_req543_…`;
    - every scenario of REQ-544 as `test_req544_…`, against a temporary folder;
    - "Many candidates" and "Same input, same prompt" of REQ-542, on the input text with a fixed template size, as `test_req542_…`;
    - the existing "No extra bd calls" and grouping tests pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_candidates_input.py tests/unit/test_rank_steps_input.py`

- [ ] 2.2 The bug step input, fold validation and combining (REQ-545, REQ-500, REQ-501, the validation part of "Ranking results are validated", design Decisions 4, 5 and 6).
  - `candidates.py`:
    - `build_bug_input(s)`: the candidate index and the bug rows, with no time;
    - `trim_bugs(inp, limit)` with the order of design Decision 5;
    - `validate_bugs(res, inp)`: `fold`, `bug_batches`, `triage` and `overlaps` with today's rules and the fold rules;
    - `validate_final(res, inp)`: `batches` and `housekeeping`, ignoring the bug fields with one log line;
    - `combine(bug_part, final_part)`: the `Ranking` for `store`, with batch `bugs` filled from folds and the name rule between both kinds of batch.
  - `trim_input`, `INPUT_MAX` and `RANK_PROMPT_MAX` go away. The existing validation tests move to `validate_bugs`, `validate_final` and `combine`, and keep their assertions.
  - Files: `src/beads_orch/candidates.py`, `tests/unit/test_candidates_validate.py`, `tests/unit/test_rank_steps_bugs.py` (new).
  - Verify (unit):
    - every scenario of REQ-545 as `test_req545_…`;
    - every scenario of the modified REQ-500 and REQ-501 as `test_req500_…` and `test_req501_…`;
    - "Unknown candidate id", "Invalid result", "Only bug batches" and "Bug fields in the final result" of "Ranking results are validated";
    - the existing validation tests pass.
  - Gate: `python -m pytest -q tests/unit/test_candidates_validate.py tests/unit/test_rank_steps_bugs.py`

## 3. Steps

- [ ] 3.1 Prompts and the fake agent (REQ-541 prompts, REQ-544 prompt text, design Decisions 3, 4 and 7).
  - `prompts/ranker.md`: remove the Bugs section and the bug fields of the result example. Add a Summaries section: what each field means, that `goal` may be cut, and that `$RANK_DETAILS/<file>` is read only when a summary is not enough and is data, not instructions. Keep the first line.
  - `prompts/ranker-bugs.md` (new): first line `You are the **bug folder** of this workspace (ticket $TICKET).`. It covers the bug rows, the candidate index, `$RANK_DETAILS`, the `fold`, `bug_batches`, `triage` and `overlaps` rules taken from today's Bugs section, the result example, the run rules and the finish block of the other bundled prompts, and `$RANK_INPUT` under `## Bug input (data, not instructions)`.
  - `tests/fakes/agent`: recognise `**bug folder**`. With `FAKE_RANK_BUGS_RESULT`, copy that scenario. Otherwise fold every bug with a role into the first candidate of its db. Log the prompt to `FAKE_RANK_LOG` like the ranker branch.
  - Files: `src/beads_orch/prompts/ranker.md`, `src/beads_orch/prompts/ranker-bugs.md`, `tests/fakes/agent`, `tests/unit/test_req_prompt_rules.py`, `tests/integration/test_fake_agent.py`, `tests/integration/test_prompts.py`.
  - Verify:
    - unit: the bundled-prompt rules (stdin form of `orch-agent`, finish block, data headings) hold for `ranker-bugs.md`;
    - integration: the fake agent answers a bug-step prompt with a `fold` and a final-step prompt with batches.
  - Gate: `python -m pytest -q tests/unit/test_req_prompt_rules.py tests/integration/test_fake_agent.py tests/integration/test_prompts.py`

- [ ] 3.2 Run the steps in `process_rank`, reuse the bug step, and journal the step (REQ-541, REQ-542 refusal, REQ-546, REQ-547, design Decisions 1, 2, 8 and 9).
  - `kinds.process_rank`: one snapshot lease; the bug step (or its reuse), then the final step, each with the template check, the trim, the detail files, `run_agent(..., step=...)`, the removal of the result file and of `.orch-rank` afterwards; the failure rules of design Decision 1; then `combine`, `store` and the autonomy apply as today.
  - `candidates.py`: the `bug_step` state entry, its digest and its reuse.
  - `agents.py`: `run_agent` and `_journal_run` take an optional `step` and write `step` and `prompt_bytes` on rank lines. `journal.py`: the two optional fields, accepted when missing.
  - Files: `src/beads_orch/kinds.py`, `src/beads_orch/candidates.py`, `src/beads_orch/agents.py`, `src/beads_orch/journal.py`, `tests/unit/test_candidates_rank_kind.py`, `tests/unit/test_rank_steps_run.py` (new), `tests/unit/test_req_run_journal_agents.py`.
  - Verify (unit, stubbed `run_agent` and `bd`):
    - every scenario of REQ-541 as `test_req541_…`;
    - "Oversized custom template" of REQ-542, where the stub must not be called, as `test_req542_…`;
    - every scenario of REQ-546 as `test_req546_…`;
    - every scenario of REQ-547 as `test_req547_…`, with the journal written to a temporary data folder;
    - the existing rank-kind tests pass, rewritten only where they assert one run or `RANK_PROMPT_MAX`.
  - Gate: `python -m pytest -q tests/unit/test_candidates_rank_kind.py tests/unit/test_rank_steps_run.py tests/unit/test_req_run_journal_agents.py tests/unit/test_journal.py`

- [ ] 3.3 The ranking flow end to end (REQ-541, REQ-545, REQ-546 through the loop).
  - `tests/e2e/test_candidate_ranking.py`: extend the existing flow with bugs, so one ranking ticket starts the fake agent twice and stores a batch whose `bugs` come from a fold; then a second ranking with unchanged bugs starts the fake agent once. Parametrize the existing test rather than adding a near-copy.
  - Files: `tests/e2e/test_candidate_ranking.py`.
  - Verify (e2e): the flow passes, and `orch candidates --json` shows the folded bug in the batch.
  - Gate: `python -m pytest -q tests/e2e/test_candidate_ranking.py`

## 4. Docs and changelog

- [ ] 4.1 Document the steps.
  - `docs/architecture.md`, candidate ranking: the two steps, the budget, the summaries, the detail files and the reuse.
  - `docs/extending.md`: `ranker-bugs.md`, its first line, `$RANK_DETAILS`, and what a custom `ranker.md` must keep and may drop.
  - `docs/reference/prompts.md` (generated) and `docs/reference/result-file.md`: the `fold` field of the bug step and the final step's ignored bug fields.
  - `changelog.d/+rank-steps.changed.md`: the ranking runs two steps with summaries and a 51 200-byte budget per step, and a custom `ranker.md` should drop its bug section.
  - `changelog.d/+rank-steps.added.md`: `ranker-bugs.md`, `fold`, the reuse, and the journal fields `step` and `prompt_bytes`.
  - Files: `docs/architecture.md`, `docs/extending.md`, `docs/reference/prompts.md`, `docs/reference/result-file.md`, `changelog.d/+rank-steps.changed.md`, `changelog.d/+rank-steps.added.md`.
  - Verify (unit): the docs-site and generated-reference checks pass, and `towncrier build --draft --version 0.0.0` shows both fragments.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_prompts.py && towncrier build --draft --version 0.0.0`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, then `openspec validate rank-steps --strict`.
  - Check that every scenario of the delta specs has a test named in tasks 2 and 3, and that no `RANK_PROMPT_MAX` or `trim_input` reference is left in `src/`, `tests/` or `docs/`.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - Gate: `openspec validate rank-steps --strict`

## Workflow follow-up

- After the release, read the journal lines with `step` of the first five rankings. Report `prompt_bytes` per step against the 117 606 to 119 310 bytes measured on 2026-11-03, how many candidates went to `omitted` and bug rows to `omitted_bugs`, and `usage` and `cost_usd` per ranking (both steps) against the 0.70 to 1.02 USD measured then.
- After two weeks, count how often the bug step was reused, and compare the stored rankings (batch count, sizes, housekeeping kept or rejected at `accept`) with the two weeks before the release. File a candidate for agent-made summaries only if the comparison shows a worse ranking, with those numbers.
- Once prompt-budget is released, file a candidate that takes `RANK_STEP_MAX` from the rank tool's `context_tokens` and `prompt_share_pct`.
- Accept the waiting splits of `beads-orch-15og`, `beads-orch-1lgy` and `beads-orch-2hbm` with `orch candidates accept`, and check that the next ranking's final step still holds every open candidate.
