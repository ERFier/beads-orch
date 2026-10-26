# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0043-change-ticket-tree-test-debt.md` with design Decisions 1–5, their rejected alternatives and the invariants paragraph. Add its line to `docs/decisions.md`.
  - Verify: the ADR follows the format of ADR-0042. It names the candidate `beads-orch-1d4i` and says that the change touches only tests and docs and is not BREAKING. No test (docs only).

## 2. Baseline

- [ ] 2.1 Before any test edit, run `pytest --collect-only -q --req-report` and `pytest --collect-only -q tests/e2e` on the change branch.
  - Verify: the REQ lines, the e2e count and the five `test_req245_…` e2e ids are written into "Measurements" in this change's `design.md` (no other file).

## 3. E2e tests of the tree check

- [ ] 3.1 Move the finding assertions of `test_req245_planner_creates_its_own_epic` into `test_req245_outside_tickets_closed_next_attempt`, after its first `_sent_back`. Then remove `test_req245_planner_creates_its_own_epic` (design Decision 1).
  - Verify (e2e): `pytest tests/e2e/test_req_plan_coverage.py -k req245` passes. The kept test asserts the finding with the change ticket, the outside id and `--parent <C>`, then the passing second attempt with `rec["epic"] == rec["change_ticket"]`.
- [ ] 3.2 Add `test_req245_b_c_spec_gap_outside_finding_and_attempts` to `tests/unit/test_specs_plan.py`, parametrized on attempt 0 and attempt 1 (design Decision 2). Add to `tests/unit/test_specs.py::test_req245_outside_tree` the assertion that an id not in `acc` is not returned. Then remove `test_req245_c_finding_lists_twenty_ids_and_a_count` and `test_req245_max_attempts_with_outside_tickets_is_needs_human` from `tests/e2e/test_req_plan_coverage.py`.
  - Verify (unit): `pytest tests/unit/test_specs_plan.py tests/unit/test_specs.py` passes with no process started. The unit test asserts the 20 ids and `… and 5 more`, the attempt count, `open` without `needs_human` at attempt 0, and one `needs_human` call with `plan keeps tickets outside the change ticket x-c` at attempt 1.

## 4. Integration test of the review labels

- [ ] 4.1 Compare the assertions of `test_req248_review_of_labelled_work_ticket` with those of `test_req248_planted_hold_labels_are_not_passed` in `tests/integration/test_ticket_tree.py`, and move any missing one into the kept test. Then remove `test_req248_review_of_labelled_work_ticket` and name the scenario "Review of a labelled work ticket" in a comment on the kept test (design Decision 4).
  - Verify (integration): `pytest tests/integration/test_ticket_tree.py` passes. The kept test asserts `--no-inherit-labels` and the labels `["role:security-review", "review", "change:tree"]`.

## 5. Docs

- [ ] 5.1 Update the test column of the REQ-245 and REQ-248 rows in `docs/security/threat-model.md`, and the REQ-245 line of its task map, to name the merged e2e test, the new unit test and the kept integration test.
  - Verify: every test name in those rows exists in `pytest --collect-only -q` (docs only).

## 6. Integration

- [ ] 6.1 Run `pytest --collect-only -q --req-report` and `pytest --collect-only -q tests/e2e` again and compare them with 2.1. For each scenario of `ticket-tree`, name a test that still shows it. Write the comparison, the e2e counts and the scenario-to-test map into "Measurements" in `design.md`. Do not run the full merge gate to measure time; orch measures this change at its merge. Run the gate `ruff check . && ruff format --check . && mypy`, the touched test files, and `openspec validate change-ticket-tree-test-debt --strict`.
  - Verify: no REQ id lost its last test, and `tests/e2e` has two tests fewer than in 2.1 (three removed, plus none added). Every `ticket-tree` scenario maps to a test. The gate, the touched test files and `openspec validate change-ticket-tree-test-debt --strict` pass.

## Workflow follow-up

- Close the candidate `beads-orch-1d4i` when the change is merged.
- No `orch.toml` change for this repo.
- After the merge, check the `Test debt measured` note on this change's epic, or the `budget` table of `orch metrics --tests`: `added_e2e` is expected at -3 or below.
