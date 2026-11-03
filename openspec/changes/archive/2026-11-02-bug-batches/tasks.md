# Tasks

Each task is one ticket. "Files" lists what it touches. "Gate" is the ticket's gate command.

Keep these reserved ids:
- ADDED requirements REQ-499 to REQ-507;
- ADR number ADR-0097;
- risk R-201.

The MODIFIED requirement keeps its name and its existing scenarios: candidate-ranking "Ranking results are validated".

Where the tests go:
- **Unit:** bug rows, the budget order, the origin rule, result validation, state, rows and keys, the autonomy and origin rule, conversion and bug-batch writes against a stubbed `beads` module, the widened label-write AST guard, the branch name, plan records of format `bugs` in `sync_specs`, the pipeline's no-op steps, and the proposer and plan handling of a batch's bugs. All in-process.
- **Integration:** `orch backlog --file/--affects` and `orch-agent backlog` with the JSON fields, as processes against the fake `bd`; `orch candidates` and `accept` with the new keys.
- **e2e:** one test of the loop, from a ranking result with a bug batch to one change merge into the base branch (task 6.1). No lower tier can show this flow.

No test may call a real model or a real `bd`. No existing test is weakened or removed.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0097-bug-batches.md` and the security docs.
  - The ADR content:
    - design Decisions 1–9 with their rejected alternatives, the invariants, R-201 and the migration;
    - which parts of ADR-0025 it amends:
      - Decision 3: the input gains `bugs` and `omitted_bugs`;
      - Decision 4: the result gains its new fields, and a result with only bug batches or verdicts is valid;
      - Decision 7: writes to bugs and backlog tickets, the widened `_add_label`, the new `_remove_label`;
    - the observations of the proposal's Why (2026-11-01: 21 open bugs, 38 untriaged tickets, the hand conversions, the user's rules of 20:15, 20:35 and 20:50), with the gate figures marked as reported by the candidate, not measured;
    - that no saving is claimed, and the measurement in the Workflow follow-up;
    - the candidate `beads-orch-qgqn`, REQ-499 to REQ-507 and the modified requirement;
    - the known limit of the origin rule and `beads-orch-ltaz`.
  - Report the decision in the result-file field `decision` with `adr` `ADR-0097` and the areas `candidates`, `pipeline` and `integration`. Do not create a decisions file.
  - Security docs:
    - `docs/security/threat-model.md`: a section `## bug-batches surfaces (ADR-0097)`. It covers bug text in the ranker and proposer prompts as untrusted data, the `Files:` and `Affects:` lines as parsed data, the new writes to non-candidate tickets with their re-checks, and the `role:` invariant;
    - `docs/security/security-requirements.md`: index lines in class `spec` for REQ-499 to REQ-507, as `<capability>: <requirement name>`;
    - `docs/security/risk-register.md`: R-201, "the ranker batches or converts the wrong tickets", with the mitigations of design "Risks".
  - Files: `docs/adr/0097-bug-batches.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`, `docs/security/risk-register.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Ranking input and result

- [ ] 2.1 Add the bug rows, the origin rule and the budget order (REQ-499, REQ-500, design Decisions 1–3).
  - `candidates.py`:
    - `origin(row)`;
    - `is_bug_row(row, planned)`, where `planned` holds the ids of the plan records in `s["specs"]`;
    - `_bug_row(db, row)`, built from the `bd list --all` row only, with `gitops.files_paths` rules applied without importing `gitops` (ADR-0025 D1; copy the rule and pin it with an equality test, as `ID_RE` does);
    - `BUGS_MAX = 80`, `BUG_SUMMARY_MAX = 300`;
    - in `build_input`, `bugs` and `omitted_bugs`, with bug rows trimmed before candidates.
  - Files: `src/beads_orch/candidates.py`, `tests/unit/test_candidates_input.py`.
  - Verify (unit): every scenario of REQ-499 and REQ-500 as `test_req499_…` and `test_req500_…`, with the `bd` call log of the stubbed `beads` module for "No extra bd calls".
  - Gate: `python -m pytest -q tests/unit/test_candidates_input.py`

- [ ] 2.2 Validate and store the new result fields (REQ-501, the modified "Ranking results are validated", design Decision 4).
  - `candidates.validate`:
    - `bug_batches`, `batches[].bugs`, `triage` and `overlaps` against the input's bug rows, candidates and `changes`;
    - the one-place-per-bug rule;
    - names unique across both batch lists;
    - validity when a batch, bug batch or verdict survives.
  - `Ranking` gains the fields. `entry` reads them, with defaults `[]` for old state. `store` saves them, and `diff` also reports bug batches.
  - Files: `src/beads_orch/candidates.py`, `tests/unit/test_candidates_validate.py`, `tests/unit/test_candidates_state.py`.
  - Verify (unit): every scenario of REQ-501 as `test_req501_…`. The existing scenarios of "Ranking results are validated" still pass, and "Only bug batches" is a new test. Old state without the fields loads.
  - Gate: `python -m pytest -q tests/unit/test_candidates_validate.py tests/unit/test_candidates_state.py`

- [ ] 2.3 Teach the ranker prompt and the fake agent (REQ-501).
  - `src/beads_orch/prompts/ranker.md`: a section "Bugs" with:
    - what a bug row is;
    - when to batch bugs (same module, area or files; at most 10; one repo; only bugs with a role);
    - when to attach bugs to a change batch;
    - `design-sized` (would change an ADR, an architecture document, a setting or a contract);
    - overlaps.
  - Extend the result example with `bug_batches`, `bugs`, `triage` and `overlaps`. Keep the first line unchanged.
  - `tests/fakes/agent`: the ranker answer may carry these fields from the fake's scenario file, as it does for `batches`.
  - Files: `src/beads_orch/prompts/ranker.md`, `tests/fakes/agent`, `tests/unit/test_candidates_rank_kind.py`.
  - Verify (unit): the rendered ranker prompt names every new result field and keeps its first line. The existing ranker e2e test (`tests/e2e/test_candidate_ranking.py`) passes unchanged.
  - Gate: `python -m pytest -q tests/unit/test_candidates_rank_kind.py tests/e2e/test_candidate_ranking.py`

## 3. Show and apply

- [ ] 3.1 Show bug batches, verdicts and overlaps, and accept their keys (REQ-502, design Decision 5).
  - `candidates.rows`: the rows `bugs:<name>` after the change batches, then `tr:<n>`, then housekeeping. Extend `KEY_RE`.
  - The table shows overlaps as lines without a key. `--json` gets `bug_batches`, `triage` and `overlaps`.
  - The autonomy and origin rule goes into `process_rank` (levels 2 and 3), and `accept` handles the new keys.
  - Files: `src/beads_orch/candidates.py`, `src/beads_orch/cli.py`, `tests/unit/test_candidates_rows.py`, `tests/integration/test_candidates_cli.py`.
  - Verify (unit): every scenario of REQ-502 as `test_req502_…`, with a stubbed `beads` module for the level and origin cases. (integration): `orch candidates --json` and `orch candidates accept tr:0` against the fake `bd`.
  - Gate: `python -m pytest -q tests/unit/test_candidates_rows.py tests/integration/test_candidates_cli.py`

- [ ] 3.2 Convert design-sized tickets (REQ-503, design Decision 6).
  - `candidates.apply` for `tr:<n>`: the re-check, then the note, the label removals, `openspec-candidate`, and priority 1 for `agent`.
  - `_add_label` also allows exactly `openspec-candidate`. Add `_remove_label`, which allows only `role:*`, `backlog` and `batch:*`.
  - Add a priority helper in `beads.py` if none exists (`bd update <id> --priority <n>`).
  - Extend the AST guard to both private functions and to the priority helper.
  - Files: `src/beads_orch/candidates.py`, `src/beads_orch/beads.py`, `tests/unit/test_candidates_guard.py`, `tests/integration/test_candidates_apply.py`.
  - Verify (unit): the AST guard. (integration, fake `bd`): every scenario of REQ-503 as `test_req503_…`, including "No role label added" over the fake `bd` call log.
  - Gate: `python -m pytest -q tests/unit/test_candidates_guard.py tests/integration/test_candidates_apply.py`

## 4. Intake

- [ ] 4.1 Record files and affected contracts in backlog findings (REQ-504).
  - `cli.add_backlog_args`: `--file` (repeatable) and `--affects` (comma-separated). `agentcli` fills them from the JSON fields `files` and `affects`.
  - `cmd_backlog` checks the fields and writes the lines `Files: …` and `Affects: …` after the details and before `Found while working on`. It exits 2 naming the field on a bad value. The dedup rule is unchanged.
  - Every bundled prompt with the `backlog` block names the two optional fields in its example. Keep the stdin form that `test_req24_f_bundled_prompts_use_the_stdin_form` checks.
  - Files: `src/beads_orch/cli.py`, `src/beads_orch/agentcli.py`, `src/beads_orch/prompts/*.md` (the `backlog` blocks only), `tests/integration/test_req_agent_stdin.py`, `tests/integration/test_prompts.py`.
  - Verify (integration, fake `bd`): every scenario of REQ-504 as `test_req504_…`. `test_req24_f_bundled_prompts_use_the_stdin_form` passes.
  - Gate: `python -m pytest -q tests/integration/test_req_agent_stdin.py tests/integration/test_prompts.py`

## 5. Bug batches as changes

- [ ] 5.1 Apply a bug batch as a plan record (REQ-505, design Decision 7).
  - `candidates.apply` for `bugs:<name>`:
    - the `integration_branches` check;
    - the member re-check and the minimum of 2;
    - reuse or create the epic `Bug batch <name>`, through a third private create function the AST guard allows, type epic, no labels;
    - `bd update <bug> --parent <epic>`;
    - the plan record `<db>:bug-batch/<name>` with `format: "bugs"`.
  - Files: `src/beads_orch/candidates.py`, `src/beads_orch/beads.py`, `tests/unit/test_candidates_guard.py`, `tests/integration/test_candidates_apply.py`.
  - Verify (integration, fake `bd`): every scenario of REQ-505 except the branch part of "Batch applied" as `test_req505_…`. (unit): the AST guard allows the epic create and nothing else.
  - Gate: `python -m pytest -q tests/unit/test_candidates_guard.py tests/integration/test_candidates_apply.py`

- [ ] 5.2 Build, finish and merge a bug batch once (REQ-505 branch, REQ-506, design Decision 8).
  - `gitops`: the integration branch of a `bugs` record is `<fix prefix>/bugs-<name>`.
  - `specs.sync_specs`: format `bugs` goes to `_change_merge` without an archive ticket. `record_plan`, `delta`, `prompt_section` and `format_on_base` skip format `bugs`.
  - The change merge of a `bugs` record counts as a change merge named `bugs-<name>` for `on_change_merged` and the pipeline start.
  - `close-candidates` and `follow-up` log `<step>: nothing to do for bug batch <name>` and pass.
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/specs.py`, `src/beads_orch/pipeline.py`, `tests/unit/test_specs.py`, `tests/unit/test_pipeline_candidates.py`, `tests/unit/test_pipeline_follow_up.py`.
  - Verify (unit, git and `bd` stubbed): the branch name; a finished `bugs` record reaches `_change_merge` with no archive ticket; "Pipeline after the batch" as `test_req506_…`. The existing `tests/e2e/test_req_change_merge.py` passes unchanged.
  - Gate: `python -m pytest -q tests/unit/test_specs.py tests/unit/test_pipeline_candidates.py tests/unit/test_pipeline_follow_up.py tests/e2e/test_req_change_merge.py`

- [ ] 5.3 Pass a change batch's bugs to the proposal and plan them into the change (REQ-507, design Decision 9).
  - `pipeline.py`, `propose`: add the batch's bug rows as `bugs` to the batch JSON.
  - `pipeline.py`, `plan`: the re-check, `bd update <bug> --parent <change ticket>` with integration branches, and a log line otherwise.
  - `proposer.md`: one rule to write a `Bugs: <id>, <id>` line when the batch has bugs, and to plan no task for them. Keep the first line.
  - Files: `src/beads_orch/pipeline.py`, `src/beads_orch/prompts/proposer.md`, `tests/unit/test_pipeline_batch.py`, `tests/unit/test_pipeline_proposal.py`, `tests/unit/test_proposer_prompt.py`.
  - Verify (unit): every scenario of REQ-507 as `test_req507_…`. (e2e, existing): `tests/e2e/test_pipeline_propose.py` passes unchanged.
  - Gate: `python -m pytest -q tests/unit/test_pipeline_batch.py tests/unit/test_pipeline_proposal.py tests/unit/test_proposer_prompt.py tests/e2e/test_pipeline_propose.py`

## 6. Flow, docs and integration

- [ ] 6.1 Add one e2e test of a bug batch (REQ-505, REQ-506).
  - In a temporary workspace with `integration_branches = true`, `[candidates] autonomy = 2`, two agent-filed bugs with a role and the fake ranker returning a bug batch of both, `orch run` must:
    - apply the batch;
    - build both bugs on `fix/bugs-<name>`;
    - merge them there;
    - merge the epic into the base branch once, after `orch approve`.
  - The test checks that the base branch gained exactly one merge commit holding both fixes.
  - Files: `tests/e2e/test_bug_batches.py` (new).
  - Verify (e2e): the test passes, and its scenario names cite REQ-505 and REQ-506.
  - Gate: `python -m pytest -q tests/e2e/test_bug_batches.py`

- [ ] 6.2 Update the docs and add the fragment.
  - `docs/guide/candidates.md`:
    - bugs in the ranking;
    - bug batches, triage and overlaps;
    - the keys and the autonomy and origin rule;
    - `--file` and `--affects`.
  - `docs/guide/changes.md`: a bug batch as a change.
  - `docs/architecture.md`: the module map entries for the new functions.
  - Fragment `changelog.d/+bug-batches.added.md`: "The candidate ranking now also sees open bugs and untriaged backlog tickets. It can batch bugs into one integration branch that merges into the base branch once, attach bugs to a change, and turn design-sized bugs into candidates; `orch backlog` records `--file` and `--affects`."
  - Files: the docs above and the fragment.
  - Verify (unit): the docs-site and docs-reference checks pass. After the repo's gate setup, `towncrier build --draft --version 0.0.0` shows the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_reference.py`

- [ ] 6.3 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, then `openspec validate bug-batches --strict`.
  - Check that every scenario of the delta specs has a test named in tasks 2–6, and that the existing candidate, pipeline and change-integration e2e tests pass unchanged.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - Gate: `openspec validate bug-batches --strict`

## Workflow follow-up

- After the release that ships this change, check that the next ranking's input holds `bugs`. Record its size in characters, the number of bug rows and the token use from the journal, and compare them with the ranking `p0qf` of 2026-11-01 (33 candidates, 256k cached and 74k written tokens). If the input nears `INPUT_MAX`, or bug rows land in `omitted_bugs`, file a candidate for a layered ranking.
- Measure the saving claimed as a hypothesis in the proposal. For the first three merged bug batches, compare the full merge gates and the gate seconds per bug (`orch metrics`, journal `gate_s`) with the direct path since 2026-10-29 (reported: 1.4 full gates and about 13 minutes per bug). Record the numbers on `beads-orch-qgqn`'s change epic.
- Review the first triage verdicts that orch applied on its own at autonomy 3. Note any agent-filed bug that was wrongly converted, and any human-filed ticket that was changed without `accept`.
- Check that a release followed the first bug-batch merge through the pipeline's `release` step.
