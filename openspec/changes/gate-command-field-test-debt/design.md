# Design

## Context

- The test budget (ADR-0029) compares a change's last passed merge gate with the repo's reference gate. For `gate-command-field` it reported +7 e2e tests against `test_budget_e2e = 5`, and +9.7 s estimated gate time against `test_budget_s = 30`. Only the e2e count is over budget.
- Collection of the change's base `1d28ecd` against `develop` at `422cb68` shows seven new e2e tests: two in `tests/e2e/test_pipeline_propose.py` and five in `tests/e2e/test_req_lifecycle_guard.py`. Each drives the fake agent and the fake `bd` through one or more `orch run --once` passes.
- The guard is two plain functions. `agents.guarded_state(issue, keep)` records the `test` field (index 3, `None` when absent). `agents.restore_ticket(db, tid, before, keep)` reads the ticket again, writes the field back with `set_metadata` or `unset_metadata` and logs a failing write as `<tid>: restoring test field failed: <code>`. It returns the line `… test field changed; orch restored them` (with ` except test field` when the write failed). `tests/unit/test_unit_guard.py` already calls both with `set_metadata`, `unset_metadata`, `issue` and `log` monkeypatched (`_guard_calls`). Its `log` stub drops the lines.
- The proposal ticket is written by `pipeline._propose`. `tests/unit/test_pipeline_proposal.py::test_req417_propose_writes_the_field_or_falls_back` runs it with `metadata_support`, `read_back_metadata` and `write_gate_command` monkeypatched, and has a case for each branch. `test_req417_value_does_not_read_back` shows the read-back fallback in process. The e2e `test_req155_b_c_d_hostile_candidate_text_in_the_created_ticket` asserts the field and the missing `TEST:` line on a real proposal flow.
- The tier rules (ADR-0020, ADR-0029): unit by default; integration only for a real process, git or a fake; e2e only for loop behaviour that no lower tier can show; one test per behaviour. ADR-0028 Decision 7 says that removing, merging or moving a test is judged by coverage. The `test-harness` requirement "A case shown in process is not repeated through processes" applies.
- A test named `test_req<n>_…` carries the marker `req("REQ-<n>")` without further code ("Requirement tests are marked"). Removing the three `test_req416_agent_…` e2e tests and the two `test_req417_…` e2e tests lowers the counts of REQ-416 (30) and REQ-417 (7). It removes no id.

## Goals / Non-Goals

**Goals:**
- Bring the e2e tests that `gate-command-field` added from seven to one.
- Keep every REQ id, every `gate-command-field` scenario and every scenario of "orch restores the run's ticket after an agent run" covered by at least one test.
- Keep every assertion of a removed test in a kept test, unless the assertion is already in one.

**Non-Goals:**
- Changing `orch` behaviour, the prompts, the fakes, the docs or the budget.
- Claiming a gate-time saving. orch measures this change at its merge and notes the result on its epic (`Test debt measured`). `orch metrics --tests` shows it.
- Revising the unit and integration tests that `gate-command-field` added.

## Decisions

### 1. One e2e flow for the guard's `test` field

`test_agent_rewrites_its_gate_command` stays and becomes the one e2e test of the field restore. It changes in three ways:
- The ticket's field is `true # SECRET_GATE_VALUE`, which passes the gate. The agent hook runs `bd update <tid> --set-metadata test=false`, which would fail the gate. The current value `pytest tests/unit/test_a.py` makes the attempt gate start pytest on a file that does not exist. That accounts for most of the test's 3.37 s, and the test cannot tell which command ran.
- After `orch run --once` it asserts the field is `true # SECRET_GATE_VALUE` again and the attempt gate passed. The implementer picks the observable, for example the ticket's `awaiting-review` label or the gate line in the ticket history. A passed gate shows that the gate ran the restored command, which the scenario "Agent rewrites its gate command" asks for.
- It takes the assertions of `test_req416_agent_removes_its_gate_command_and_it_is_restored`: orch's output holds `<tid>: Agent changed test field changed; orch restored them`. `SECRET_GATE_VALUE` and `false` appear neither in the output nor in any history entry that mentions the test field. `test_req416_agent_removes_its_gate_command_and_it_is_restored` is removed. The removal case stays in process as the unit case `("pytest a", {}, ("set", "db", "t1", "test", "pytest a"))`.

Rejected: keeping the "removes" test because it unsets instead of sets. Both run the same `guarded_state` → agent → `restore_ticket` → `set_metadata` path. Only the agent's `bd` call differs, and the unit cases show both inputs.
Rejected: one parametrized e2e test for rewrite, remove and add. Each parameter is a collected e2e test and starts its own workspace and loop pass. That would not lower the count.

### 2. Adding a field and a failing restore are shown in process

`test_agent_adds_a_gate_command` and `test_req416_agent_adds_a_gate_command_log_has_no_value` are removed. The unit case `(None, {"test": "true"}, ("unset", "db", "t1", "test"))` of `test_restore_ticket_writes_back_the_test_field` already shows the `unset_metadata` call and a returned line without values. To cover the e2e assertion that no value reaches orch's output, `_guard_calls` keeps the log lines it now drops. The test asserts that no line holds the old or the new value.

`test_req416_failing_gate_command_restore_is_logged_and_loop_continues` is removed. `test_restore_ticket_failing_test_field_restore_is_logged_not_raised` gets the assertions that the log holds `t1: restoring test field failed: 1` and no line holds the old value `pytest a`. That the loop goes on after a failing restore is the same path for every field. The REQ-20 (f) e2e tests (`test_req20_f_failing_assignee_restore_…`, `…_reopen_…`, `…_label_restore_…`) keep showing it.

Rejected: keeping the failing restore in e2e because the `test` field is new. `restore_ticket` handles all four fields through the same `attempt` helper, so a fourth process-level copy adds no loop outcome.

### 3. The proposal ticket's field is shown by the existing flow and in process

`test_req417_proposal_ticket` is removed. `test_req155_b_c_d_hostile_candidate_text_in_the_created_ticket` already asserts `t["metadata"]["test"] == "true b"` and that no description line starts with `TEST:`. It gets `@pytest.mark.req("REQ-417")` and a comment naming the scenario "Proposal ticket", so REQ-417 keeps an e2e test.

`test_req417_old_bd` is removed. In the case `(False, True, True, None, 0)` of `test_req417_propose_writes_the_field_or_falls_back`, the description handed to `create_child` must equal `pipeline.proposal_text(…)` with `gate_line=True` for the same arguments. That is the text before `gate-command-field`, whose second paragraph is `TEST: true`, as the removed e2e test asserted. The fake `bd` without metadata stays covered: its probe by `test_req418_old_bd_probe_line_appears_once_for_several_writes` (integration), and its `orch doctor` result by `tests/integration/test_doctor_checks.py`.

Rejected: keeping `test_req417_old_bd` as the one e2e test of a `bd` without metadata. The branch is chosen by `beads.metadata_support`, which the integration test runs against the fake. The text is chosen by `pipeline._propose`, which the unit test runs. No loop behaviour lies between them.

### 4. Coverage is checked, not gate time

Before the first test edit and after the last one, the implementer runs `pytest --collect-only -q --req-report` and `pytest --collect-only -q tests/e2e`. No REQ id may lose its last test. Only the counts of REQ-416 and REQ-417 may go down. `tests/e2e` must hold six tests fewer than before. Every scenario of `gate-command-field` and of the guard requirement must still map to a named test. The integration task writes this into "Measurements" below. Following the candidate, the implementer does not run the full merge gate to measure time. orch's budget check at this change's merge does that.

Rejected: a test that asserts test counts or durations. Tests assert no wall-clock duration below 5 s (test-harness), and a count test would break on every new test.

## Invariants

The change touches only tests. No code under `src/beads_orch` changes. Branches still move only through `merge_into`, orch never pushes, and hooks still cannot stop the loop. The tests stay offline with the fakes, and `tests/fakes/` is unchanged.

## Risks / Trade-offs

- [The unit tests of `restore_ticket` pass while the loop no longer restores the field] → the kept e2e flow of Decision 1 asserts the restored field and a gate that passed with it, so the loop path stays covered.
- [A removed e2e test had an assertion no kept test has] → before removing each test, the implementer compares its assertions with the kept tests named in Decisions 1–3. Any assertion missing there moves into a kept test.
- [The new gate command `true # SECRET_GATE_VALUE` reaches the output through the gate's own lines] → the removed "removes" test already ran this value through a passing gate and asserted that it is not in the output. If the kept test fails on that assertion, that is a finding against REQ-416, filed with `orch backlog`, not a reason to drop the assertion.
- [The time saved is small] → about 7.1 s of call time in one local run for the six removed tests, and part of the kept test's 3.37 s. This change aims at the e2e count. orch's budget check at its merge is the authoritative measurement.

## Measurements

### Before (task 1.1)

(filled in by task 1.1)

### After (task 4.1)

(filled in by task 4.1)
