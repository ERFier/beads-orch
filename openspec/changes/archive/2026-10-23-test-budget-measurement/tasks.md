# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0034-test-budget-measurement.md`, amending ADR-0029 Decisions 5–7 and 9, with design Decisions 1–6, their rejected alternatives, the "Measurements" table and the invariants. Add its line to `docs/decisions.md`. Mark ADR-0029 as amended by ADR-0034 in its status line.
  - Verify: the ADR follows the format of ADR-0029 and says the change is not BREAKING for `orch.toml` or result files. It names the new record keys `est_s` and `noise_s`, the two new `budget` columns, the `Test debt measured` note and the new candidate bullet.
  - Verify: it settles where the candidate-id lookup lives so that `gitops` does not import `pipeline` at module level (design Decision 3), and names the security-sensitive tickets (the candidate choice and the new note, both Beads writes that quote journal data).

## 2. Measurement

- [ ] 2.1 Add `est_s` (design Decision 1) and `noise_s` (Decision 2) to the result of `journal.test_budget`, keeping every existing key and value.
  - Verify by extending the parametrized `test_req180_test_budget` in `tests/unit/test_test_budget.py` with the spec cases: the 10.0 s group-mean example, removed tests giving a negative `est_s`, a missing summary or zero group seconds giving `None`, the ten-gate example giving `noise_s` 148.3, two earlier gates giving `None`, and the change's own gates never counted for the noise. No new test file.
- [ ] 2.2 Re-measure the open debt with the new function: compute `journal.test_budget` for `beads-orch-5uxr` and `beads-orch-9fth` from the journal lines named in design Decision 6 (read-only, from a copy of the journal), and record `est_s`, `added_e2e` and `noise_s` in the ADR's "Measurements" (design Decision 6). Otherwise keep the current behaviour and record the numbers.
  - Verify: both values are written into the ADR. No test changes for `beads-orch-h9i3`.

## 3. The budget check

- [ ] 3.1 In `gitops._test_budget`, decide "over" on `est_s` instead of `added_s`, and write the new epic note and log line (design Decision 2).
  - Verify in `tests/integration/test_test_budget.py` by adapting the existing over-budget, within-budget and note-line tests (`test_over_budget_notes_epic_and_files_candidate`, `test_within_or_unset_budget_stores_result_only`, `test_req177_cd_create_argv_and_epic_note_line`) to the spec scenarios "Gate time over budget", "Within budget", "Wall time alone" and "Unknown estimate", as parametrized cases.
- [ ] 3.2 Skip the change's own candidate ids when choosing the open `test-debt` ticket, with the lookup placed as the ADR says (design Decision 3). A failed lookup is logged and uses the empty set.
  - Verify with one integration case in `tests/integration/test_test_budget.py`, added as a parameter of `test_req178_ac_one_note_or_one_candidate_and_no_other_write`: the only open `test-debt` ticket is a candidate of the merging change, the change is over budget, a new candidate gets the data, and the change's own candidate gets no note. Add one parameter to `test_req179_e_failures_never_change_the_merge` for a failing lookup.
- [ ] 3.3 Append the `Test debt measured` note for a change whose candidates include an open `test-debt` ticket (design Decision 4), within budget too, once per change.
  - Verify with one parametrized integration test in `tests/integration/test_test_budget.py`: a test-debt change within budget gets exactly one such note with R's and G's wall seconds and test counts; an ordinary change within budget gets none; a second handling adds none; a hostile group name stays inside escaped JSON and no line of the note starts with `TEST:`.
- [ ] 3.4 Replace the measuring bullets of `gitops.test_debt_text` with the bullet of design Decision 5, and stop reading `gate_setup` and `test_command` there.
  - Verify by changing `test_test_debt_names_configured_full_gate_with_setup` in `tests/integration/test_test_budget.py` to assert the spec scenario "Candidate text" (the orch-measures sentence, and neither the configured setup nor the test command in the text). The e2e test `test_over_budget_change_files_one_undispatched_test_debt_candidate` in `tests/e2e/test_gate_scope_flow.py` still files exactly one candidate. Its fake gate adds 4 e2e tests of 0.1 s each, so `est_s` may not exceed `test_budget_s = 1` on every machine. The test therefore also sets `test_budget_e2e = 0`, so that `added_e2e` 4 exceeds the budget deterministically. It stays one test.
- [ ] 3.5 Update `docs/extending.md` ("The test budget"), `docs/architecture.md` (the `journal.py` row, the State table row, the change-merge paragraph), the README gate section and `docs/agents/tester.md` (design Decision 5) to the new signal, the note and the candidate text. Write `changelog.d/+test-budget-measurement.changed.md`: `test_budget_s` is compared with the estimate `est_s`, the `budget` table and `metrics-budget.csv` gain `est_s` and `noise_s`, test-debt changes are measured by orch, and the note never lands on a candidate the change closes.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment; the bundled-content guard test passes.

## 4. Metrics

- [ ] 4.1 Add `est_s` and `noise_s` to the `budget` rows of `journal.test_tables`, the `budget` grid of `orch metrics --tests` (after `added_s`, `est_s` as `f"{v:+.1f}"`, `noise_s` as `f"{v:.1f}"`, `-` for unknown) and `metrics-budget.csv` (header `change,gate_s,added_s,noise_s,est_s,added_tests,added_e2e`, empty cell for unknown).
  - Verify by extending `test_req181_budget_table` in `tests/unit/test_metrics_tests.py` with the spec scenario "Estimate and noise per change"; the `--tests` assertion in `tests/integration/test_logs_metrics.py` gains the two columns.

## 5. Prompts

- [ ] 5.1 Add the gate-time sentence of design Decision 5 to the measuring-step rule of `src/beads_orch/prompts/planner.md`, keeping its first line and the spec-input headings.
  - Verify by extending `test_planner_fallback_rule_is_rendered_before_commands` in `tests/unit/test_prompts.py` with the new sentence; `tests/fakes/agent` is unchanged and the existing planner flows pass.

## 6. Integration

- [ ] 6.1 Run the merge gate command and `openspec validate test-budget-measurement --strict` on the integration branch.
  - Verify: both pass.

## Workflow follow-up

- After archive, close `beads-orch-6b2w`, `beads-orch-5fqb` and `beads-orch-h9i3` (done by `close-candidates`).
- Unblock `beads-orch-5wwl` (held until `beads-orch-6b2w`).
- No `orch.toml` change. After the release, the human decides whether `test_budget_s = 30` in `[repos.beads-orch]` stays, with `est_s` and `noise_s` of the next changes in `orch metrics --tests`.
- After the release, check:
  - the next change merge stores `est_s` and `noise_s` in its `test_budget` record;
  - no `test-debt` candidate is filed for a change that adds no tests;
  - the next test-debt change's epic gets a `Test debt measured` note, and no agent task runs the full gate.
