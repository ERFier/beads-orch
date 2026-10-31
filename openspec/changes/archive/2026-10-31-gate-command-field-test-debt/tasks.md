# Tasks

Each task is one ticket. This change reserves no ADR number and no REQ id, and changes no file under `src/beads_orch`, `docs/` or `tests/fakes/`. Run every gate after the repo's `gate_setup`.

## 1. Baseline

- [ ] 1.1 Before any test edit, run `pytest --collect-only -q --req-report` and `pytest --collect-only -q tests/e2e` on the change branch.
  - Verify: write the lines for REQ-20, REQ-416, REQ-417, REQ-418, REQ-419 and REQ-420, the list of REQ ids, the e2e count and the seven e2e ids named in `proposal.md` into "Measurements" in this change's `design.md`, and into no other file. No test (measurement only).

## 2. Lifecycle guard tests

- [ ] 2.1 Rewrite `tests/e2e/test_req_lifecycle_guard.py::test_agent_rewrites_its_gate_command` as in design Decision 1: field `true # SECRET_GATE_VALUE`, agent hook `--set-metadata test=false`, and assertions for the restored field, a passed attempt gate, the restore line in the output, and no value in the output or the history. Then remove `test_req416_agent_removes_its_gate_command_and_it_is_restored`.
  - Verify (e2e): `pytest tests/e2e/test_req_lifecycle_guard.py` passes. The kept test asserts the restored field, the passed attempt gate, `<tid>: Agent changed test field changed; orch restored them` in the output, and neither `SECRET_GATE_VALUE` nor the agent's value in the output or the test-field history entries.
- [ ] 2.2 In `tests/unit/test_unit_guard.py`, keep the log lines in `_guard_calls`. In `test_restore_ticket_writes_back_the_test_field`, assert that no log line holds the old or the new value. In `test_restore_ticket_failing_test_field_restore_is_logged_not_raised`, assert the line `t1: restoring test field failed: 1` and that no line holds `pytest a` (design Decision 2). Then remove `test_agent_adds_a_gate_command`, `test_req416_agent_adds_a_gate_command_log_has_no_value` and `test_req416_failing_gate_command_restore_is_logged_and_loop_continues` from `tests/e2e/test_req_lifecycle_guard.py`.
  - Verify (unit): `pytest tests/unit/test_unit_guard.py` passes and starts no process. The REQ-20 (f) e2e tests are unchanged.

## 3. Proposal ticket tests

- [ ] 3.1 Add `@pytest.mark.req("REQ-417")` and a comment naming the scenario "Proposal ticket" to `tests/e2e/test_pipeline_propose.py::test_req155_b_c_d_hostile_candidate_text_in_the_created_ticket`. In the case without metadata support of `tests/unit/test_pipeline_proposal.py::test_req417_propose_writes_the_field_or_falls_back`, assert that the description equals `pipeline.proposal_text(…, gate_line=True)` for the step's arguments (design Decision 3). Then remove `test_req417_proposal_ticket`, `test_req417_old_bd` and the helper `_no_gate_line` from `tests/e2e/test_pipeline_propose.py`.
  - Verify (unit, e2e): `pytest tests/unit/test_pipeline_proposal.py tests/e2e/test_pipeline_propose.py` passes. `pytest --collect-only -q --req-report` still lists REQ-417 with a test in `tests/e2e/test_pipeline_propose.py`.

## 4. Integration

- [ ] 4.1 Run `pytest --collect-only -q --req-report` and `pytest --collect-only -q tests/e2e` again and compare them with 1.1. For each scenario of `gate-command-field` and of "orch restores the run's ticket after an agent run" (ticket-lifecycle-guard), name a test that still shows it. Write the comparison, the e2e counts and the scenario-to-test map into "Measurements" in `design.md`. Do not run the full merge gate to measure time; orch measures this change at its merge. Run `ruff check . && ruff format --check . && mypy`, the touched test files, and `openspec validate gate-command-field-test-debt --strict`.
  - Verify: no REQ id lost its last test. Only REQ-416 and REQ-417 have lower counts. `tests/e2e` holds six tests fewer than in 1.1. Every scenario maps to a collected test. The static gate, the touched test files and `openspec validate gate-command-field-test-debt --strict` pass.

## Workflow follow-up

- No `orch.toml` change for this repo.
- After the merge, check the `Test debt measured` note on this change's epic, or the `budget` table of `orch metrics --tests`. `added_e2e` is expected at -6.
