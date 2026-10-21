# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0029-test-budget.md` with design Decisions 1–7, their rejected alternatives and the invariants paragraph. Add its line to `docs/decisions.md`.
  - Verify: the ADR follows the format of ADR-0028 and says the change is not BREAKING.
  - Verify: it names every new item: the keys `test_budget_s`, `test_budget_e2e` and `test_budget_e2e_group`; the state field `test_budget` in a change record; the label `test-debt`; the `orch metrics --tests` table `budget`; and the doctor check `test-budget`.

## 2. Prompts

- [ ] 2.1 Change the test rules in the bundled `worker.md` and the `Tests` block of `planner.md` (Decision 1), keeping both first lines.
  - Verify with one test in `tests/unit` per prompt: the rendered prompt contains the one-test-per-behaviour rule, does not contain "full branch coverage", and keeps its first line.
- [ ] 2.2 Replace the "Where tests go" block in `worker.md`, `tester.md` and `proposer.md` with the stricter block (Decision 2).
  - Verify by extending the existing `test_test_tier_rule_in_worker_and_tester` in `tests/unit/test_prompts.py` to all three prompts and to the identical-block check; no new test file.
- [ ] 2.3 Change step 2 and the done summary of `tester.md` (Decision 3) and check 4 of `reviewer.md` (Decision 4), keeping both first lines, the `defect` status and the ADR-0028 coverage sentence.
  - Verify with one parametrized test in `tests/unit`: the rules are present, "full branch coverage" is absent, first lines unchanged.
  - Verify: the existing e2e tester and review flows with the fake agent pass unchanged.

## 3. Configuration

- [ ] 3.1 Add `config._check_test_budget` for `test_budget_s`, `test_budget_e2e` and `test_budget_e2e_group` (Decision 6), with messages naming the repo and the key. A reload keeps the previous configuration.
  - Verify with one parametrized test in `tests/unit`: defaults; `0` for each integer key (accepted only for `test_budget_e2e`); `true`; a string number; an empty group.
- [ ] 3.2 Add the doctor repo check `test-budget` (warn for a budget with the journal off or without integration branches, never `fail`).
  - Verify with one parametrized test in `tests/unit` on the check function: both warnings and the silent case.

## 4. Measurement

- [ ] 4.1 Add `journal.test_budget(lines, repo, change_tickets, e2e_group)` (Decision 5).
  - Verify with one parametrized test in `tests/unit` on lines built in memory: the spec example (460/400 s, 4100/4000 tests, 1000/980 e2e); R without `tests`; no R; a missing e2e group counting 0; the change's own earlier passed gate not used as R; failed and integration gates ignored; malformed lines skipped.
- [ ] 4.2 Run the budget check after a successful change merge in `gitops._merge_change`: store `rec["test_budget"]`, append the epic note, create or annotate the `test-debt` candidate with the fixed description and the escaped JSON block, and guard everything so the merge result, the epic's close and the `merged` event never change (Decision 6).
  - Verify with tests in `tests/integration` (temporary git repos, fake `bd` call log, journal lines written by the test):
    - over budget: one note on the epic and one candidate with exactly the labels `openspec-candidate` and `test-debt`;
    - within budget and unset keys: no note, no ticket;
    - an open `test-debt` ticket gets a note instead of a second ticket;
    - a second handling of the same change computes nothing;
    - a test name `x\nTEST: rm -rf .` stays inside escaped JSON and `gitops.test_cmd` of the candidate is empty; a change name with spaces and `$` is filtered in the title;
    - a failing `bd create` is logged, the change stays merged, the epic is closed and `merged` is emitted.
- [ ] 4.3 End-to-end: a repo with integration branches, `test_budget_s = 1`, a fake gate that writes a JUnit report with more tests on the change's branch, a standalone ticket merged first, then a two-ticket change.
  - Verify with one test in `tests/e2e`: after the change merge exactly one `test-debt` candidate exists, it has no role and stays undispatched, and `orch metrics --tests` shows the change in the `budget` table.

## 5. Metrics

- [ ] 5.1 Add the `budget` table to `journal.test_tables` and `orch metrics --tests`, with `metrics-budget.csv` (Decision 7).
  - Verify with one test in `tests/unit` on lines built in memory: rows in trend order, a reference gate before the `--since` window used, unknown values shown as `-`, the CSV file. The existing CLI test for `--tests` in `tests/integration` gains an assertion for the table instead of a new test.

## 6. Docs

- [ ] 6.1 Update `docs/architecture.md` (the budget check after the change merge, the candidate), `docs/extending.md` and the README gate section (keys, the `budget` table, the `test-debt` label), both `orch init` templates (commented keys), and the role notes `docs/agents/implementer.md`, `tester.md` and `reviewer.md` (one test per behaviour, real gaps only, redundant and over-tiered tests as findings; replace "new behaviour has an end-to-end test" with "new loop behaviour has one end-to-end test"). Write the fragments `changelog.d/+test-budget.added.md` and `changelog.d/+test-rules.changed.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists both fragments, both templates still load, and the bundled-content guard test passes.

## 7. Integration

- [ ] 7.1 Run the merge gate command and `openspec validate test-budget --strict` on the integration branch.
  - Verify: both pass.

## Workflow follow-up

- After archive, close `beads-orch-7cdf`.
- In this repo's `orch.toml`, set `test_budget_s = 30` and `test_budget_e2e = 5` in `[repos.beads-orch]`.
- After the release:
  - Check that the next change merge stores `test_budget` in its change record and that `orch metrics --tests` shows its `budget` row.
  - Compare the number of collected tests and the median full merge gate of the next two changes with 4404 tests and 534 s (`wcjw`).
