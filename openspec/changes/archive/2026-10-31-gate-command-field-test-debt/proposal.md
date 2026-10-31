# Proposal

## Why

- **The change `gate-command-field` (epic `beads-orch-os2m`) went over the test budget of beads-orch at its change merge.** orch's budget check (ADR-0029) reported +7 e2e tests against `test_budget_e2e = 5`, and +9.7 s estimated gate time against `test_budget_s = 30` (wall -17.5 s, noise 61.2 s). The time is within its budget; the e2e count is not. orch filed the candidate `beads-orch-f9vg`.
- **Measured on 2026-10-31** (`pytest --collect-only -q tests/e2e` on a `git archive` copy of the change's base `1d28ecd` and on `develop` at `422cb68`): `tests/e2e` grew from 840 to 847 tests. All seven new ones are in the change's diff:
  - `tests/e2e/test_pipeline_propose.py::test_req417_proposal_ticket` (1.22 s),
  - `tests/e2e/test_pipeline_propose.py::test_req417_old_bd` (1.21 s),
  - `tests/e2e/test_req_lifecycle_guard.py::test_agent_rewrites_its_gate_command` (3.37 s),
  - `tests/e2e/test_req_lifecycle_guard.py::test_agent_adds_a_gate_command` (0.84 s),
  - `tests/e2e/test_req_lifecycle_guard.py::test_req416_agent_removes_its_gate_command_and_it_is_restored` (0.84 s),
  - `tests/e2e/test_req_lifecycle_guard.py::test_req416_agent_adds_a_gate_command_log_has_no_value` (0.83 s),
  - `tests/e2e/test_req_lifecycle_guard.py::test_req416_failing_gate_command_restore_is_logged_and_loop_continues` (0.83 s).

  The times are call times of one local run (`--durations=0`, 9.2 s in total for the seven).
- **Some of these tests repeat a case, or show it at too high a tier.**
  - `test_req417_proposal_ticket` asserts that the proposal ticket has `metadata.test` and no `TEST:` line. The changed `test_req155_b_c_d_hostile_candidate_text_in_the_created_ticket` in the same file already asserts both on the same proposal flow (`"TEST:" not in head and t["metadata"]["test"] == "true b"`). The unit test `test_req417_propose_writes_the_field_or_falls_back` shows the same in process.
  - `test_req417_old_bd` asserts the `TEST:` line of the proposal ticket when `bd` has no metadata. The unit case `(False, True, True, None, 0)` of `test_req417_propose_writes_the_field_or_falls_back` shows that branch of `pipeline._propose`. The integration test `test_req418_old_bd_probe_line_appears_once_for_several_writes` shows the probe against the fake `bd` without metadata.
  - `test_agent_adds_a_gate_command` and `test_req416_agent_adds_a_gate_command_log_has_no_value` run the same agent hook (`--set-metadata test=…` on a ticket without the field) and assert the same result. The unit case `(None, {"test": "true"}, ("unset", …))` of `tests/unit/test_unit_guard.py::test_restore_ticket_writes_back_the_test_field` shows the unset and a change line without values.
  - `test_req416_agent_removes_its_gate_command_and_it_is_restored` runs the same restore path as `test_agent_rewrites_its_gate_command` (a set field changed by the agent and written back). The unit case `("pytest a", {}, ("set", …))` shows the removal in process.
  - `test_req416_failing_gate_command_restore_is_logged_and_loop_continues` checks that a failing `--unset-metadata` is logged and does not stop the loop. `test_restore_ticket_failing_test_field_restore_is_logged_not_raised` shows that `agents.restore_ticket` does not raise and returns the `except test field` line. The REQ-20 (f) e2e tests already show that a failing restore through `restore_ticket` leaves the loop running.
  - `test_agent_rewrites_its_gate_command` stores `pytest tests/unit/test_a.py` as the field, so the attempt gate starts pytest on a missing file. This is why it takes 3.37 s, and it does not show which command the gate ran.

Candidates: beads-orch-f9vg

This change takes the candidate `beads-orch-f9vg` (test debt of the change `gate-command-field`).

Out of scope:
- The tests `gate-command-field` added in `tests/unit` and `tests/integration` that show one behaviour each, and the e2e flows it only extended (`test_flow.py`, `test_req155_b_c_d_…`).
- Gate time of the whole suite (ADR-0028 `gate-debt`), and any change to `orch` behaviour, its prompts, `tests/fakes/`, `orch.toml` or the budget.

## What Changes

- **One e2e test of the lifecycle guard's `test` field stays.** `test_agent_rewrites_its_gate_command` gets the assertions of `test_req416_agent_removes_its_gate_command_and_it_is_restored`: the restore line in orch's output and no field value in the output or the ticket history. It uses a field whose command passes the gate and an agent rewrite whose command fails it, and asserts that the attempt gate passed. That shows the gate ran the restored command.
- **Four e2e tests of the guard move to the unit tier.** The two "adds" tests and the failing restore test are removed. `tests/unit/test_unit_guard.py` gets the missing assertions: no field value in any log line of `restore_ticket`, and the line `t1: restoring test field failed: 1` for a failing write. The "removes" case is already a unit case. Its e2e copy is folded into the kept test, as described above.
- **Both e2e tests of the proposal ticket go.** `test_req155_b_c_d_hostile_candidate_text_in_the_created_ticket` gets the marker `req("REQ-417")` and a comment naming the scenario "Proposal ticket". The unit case for a `bd` without metadata asserts the whole description with its `TEST:` line, as before `gate-command-field` (scenario "Old bd").
- **Coverage is kept.** Every REQ id that `pytest --req-report` lists before the change keeps at least one test, and every scenario of `gate-command-field` and of "orch restores the run's ticket after an agent run" (ticket-lifecycle-guard) keeps a test.
- **The e2e count goes from +7 to +1 against the change's base**, measured by collection. This change makes no claim about gate time. orch's budget check at this change's merge measures it (ADR-0029).

No new `orch.toml` key, state field, CLI command, result field, hook event or module. No change to `src/beads_orch`, the prompts, the docs or `tests/fakes/`. Not BREAKING. No changelog fragment, because nothing changes for users. This change reserves no ADR number and no REQ id. It applies the tier rules of ADR-0020, ADR-0028 (Decision 7) and ADR-0029.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `test-harness`: the gate command field cases (the proposal ticket's field and its fallback, and the guard's restore of the `test` field, its log lines and its failure) are shown in process or in existing flows. e2e keeps one flow in which an agent changes the run's ticket's gate command.

## Impact

- **Tests only:**
  - `tests/e2e/test_req_lifecycle_guard.py`: one test rewritten, four tests removed;
  - `tests/e2e/test_pipeline_propose.py`: two tests and the helper `_no_gate_line` removed; one `req` marker added to an existing test;
  - `tests/unit/test_unit_guard.py`: assertions added to two existing tests;
  - `tests/unit/test_pipeline_proposal.py`: one assertion added to an existing parametrized test.
- **Docs:** none. No doc names a removed test. The REQ ↔ test mapping in `docs/security/security-requirements.md` (gate-command-field paragraph) names files that still hold the REQ's tests.
- **Invariants:** unchanged. No code under `src/beads_orch` changes, so nothing new pushes, tags, moves a branch or changes hook behaviour. Tests stay offline with the fakes.
