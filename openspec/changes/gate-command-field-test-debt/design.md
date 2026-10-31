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

Measured commit: `1d96f65`

Commands (after gate setup):

- `python -m pytest --collect-only -q --req-report`
- `python -m pytest --collect-only -q tests/e2e`

REQ report lines:

```text
REQ-20 28
REQ-416 30
REQ-417 7
REQ-418 53
REQ-419 6
REQ-420 2
```

REQ ids in the report: REQ-4, REQ-10, REQ-11, REQ-12, REQ-13, REQ-14, REQ-15, REQ-16, REQ-17, REQ-18, REQ-19, REQ-20, REQ-21, REQ-22, REQ-24, REQ-25, REQ-26, REQ-27, REQ-28, REQ-29, REQ-30, REQ-31, REQ-32, REQ-33, REQ-34, REQ-35, REQ-36, REQ-37, REQ-38, REQ-39, REQ-40, REQ-41, REQ-42, REQ-43, REQ-44, REQ-45, REQ-46, REQ-47, REQ-48, REQ-49, REQ-50, REQ-51, REQ-52, REQ-53, REQ-55, REQ-56, REQ-57, REQ-58, REQ-59, REQ-60, REQ-61, REQ-62, REQ-64, REQ-65, REQ-66, REQ-67, REQ-68, REQ-69, REQ-70, REQ-71, REQ-72, REQ-73, REQ-74, REQ-75, REQ-76, REQ-77, REQ-78, REQ-79, REQ-80, REQ-81, REQ-82, REQ-83, REQ-85, REQ-86, REQ-87, REQ-88, REQ-89, REQ-90, REQ-91, REQ-93, REQ-94, REQ-95, REQ-96, REQ-97, REQ-98, REQ-99, REQ-100, REQ-101, REQ-102, REQ-103, REQ-104, REQ-105, REQ-106, REQ-107, REQ-108, REQ-109, REQ-110, REQ-111, REQ-112, REQ-113, REQ-114, REQ-115, REQ-116, REQ-117, REQ-118, REQ-119, REQ-120, REQ-121, REQ-122, REQ-123, REQ-124, REQ-125, REQ-126, REQ-127, REQ-128, REQ-129, REQ-130, REQ-131, REQ-132, REQ-133, REQ-134, REQ-135, REQ-136, REQ-137, REQ-138, REQ-139, REQ-140, REQ-141, REQ-142, REQ-143, REQ-144, REQ-145, REQ-146, REQ-147, REQ-148, REQ-149, REQ-150, REQ-151, REQ-152, REQ-153, REQ-154, REQ-155, REQ-156, REQ-157, REQ-158, REQ-159, REQ-160, REQ-161, REQ-162, REQ-163, REQ-164, REQ-165, REQ-166, REQ-167, REQ-168, REQ-169, REQ-170, REQ-171, REQ-172, REQ-173, REQ-174, REQ-175, REQ-176, REQ-177, REQ-178, REQ-179, REQ-180, REQ-181, REQ-182, REQ-183, REQ-184, REQ-185, REQ-186, REQ-187, REQ-188, REQ-189, REQ-190, REQ-191, REQ-196, REQ-197, REQ-198, REQ-199, REQ-200, REQ-201, REQ-202, REQ-203, REQ-204, REQ-205, REQ-206, REQ-207, REQ-208, REQ-209, REQ-210, REQ-211, REQ-212, REQ-213, REQ-214, REQ-215, REQ-216, REQ-217, REQ-218, REQ-219, REQ-220, REQ-221, REQ-222, REQ-223, REQ-224, REQ-225, REQ-226, REQ-227, REQ-228, REQ-229, REQ-230, REQ-234, REQ-235, REQ-236, REQ-237, REQ-238, REQ-239, REQ-240, REQ-241, REQ-242, REQ-243, REQ-244, REQ-245, REQ-246, REQ-247, REQ-248, REQ-249, REQ-250, REQ-251, REQ-252, REQ-253, REQ-254, REQ-255, REQ-256, REQ-257, REQ-258, REQ-259, REQ-260, REQ-261, REQ-262, REQ-263, REQ-264, REQ-265, REQ-266, REQ-267, REQ-268, REQ-269, REQ-270, REQ-271, REQ-272, REQ-273, REQ-274, REQ-275, REQ-276, REQ-277, REQ-278, REQ-279, REQ-280, REQ-281, REQ-282, REQ-283, REQ-284, REQ-285, REQ-286, REQ-287, REQ-288, REQ-289, REQ-290, REQ-291, REQ-292, REQ-293, REQ-294, REQ-295, REQ-296, REQ-297, REQ-298, REQ-299, REQ-300, REQ-301, REQ-302, REQ-303, REQ-304, REQ-305, REQ-306, REQ-307, REQ-308, REQ-309, REQ-310, REQ-311, REQ-322, REQ-323, REQ-324, REQ-325, REQ-326, REQ-327, REQ-328, REQ-329, REQ-330, REQ-331, REQ-332, REQ-333, REQ-334, REQ-335, REQ-336, REQ-337, REQ-338, REQ-339, REQ-340, REQ-341, REQ-342, REQ-343, REQ-344, REQ-345, REQ-346, REQ-347, REQ-348, REQ-349, REQ-350, REQ-351, REQ-352, REQ-353, REQ-354, REQ-355, REQ-356, REQ-357, REQ-358, REQ-359, REQ-360, REQ-361, REQ-362, REQ-363, REQ-364, REQ-365, REQ-366, REQ-367, REQ-368, REQ-369, REQ-370, REQ-371, REQ-372, REQ-373, REQ-374, REQ-375, REQ-376, REQ-377, REQ-378, REQ-379, REQ-380, REQ-381, REQ-382, REQ-383, REQ-384, REQ-385, REQ-386, REQ-387, REQ-388, REQ-389, REQ-390, REQ-391, REQ-392, REQ-393, REQ-394, REQ-395, REQ-396, REQ-397, REQ-398, REQ-399, REQ-400, REQ-401, REQ-402, REQ-403, REQ-404, REQ-405, REQ-406, REQ-407, REQ-408, REQ-409, REQ-410, REQ-411, REQ-412, REQ-413, REQ-414, REQ-415, REQ-416, REQ-417, REQ-418, REQ-419, REQ-420

E2E tests collected: 847

Named tests (all collected):

- `tests/e2e/test_pipeline_propose.py::test_req417_proposal_ticket`
- `tests/e2e/test_pipeline_propose.py::test_req417_old_bd`
- `tests/e2e/test_req_lifecycle_guard.py::test_agent_rewrites_its_gate_command`
- `tests/e2e/test_req_lifecycle_guard.py::test_agent_adds_a_gate_command`
- `tests/e2e/test_req_lifecycle_guard.py::test_req416_agent_removes_its_gate_command_and_it_is_restored`
- `tests/e2e/test_req_lifecycle_guard.py::test_req416_agent_adds_a_gate_command_log_has_no_value`
- `tests/e2e/test_req_lifecycle_guard.py::test_req416_failing_gate_command_restore_is_logged_and_loop_continues`

### After (task 4.1)

Measured commit: `b33af74`

Commands (after gate setup): `python -m pytest --collect-only -q --req-report` and `python -m pytest --collect-only -q tests/e2e`.

REQ report lines:

```text
REQ-20 28
REQ-416 27
REQ-417 6
REQ-418 53
REQ-419 6
REQ-420 2
```

- No REQ id from the Before list is missing: the report lists the same 390 ids and no new one.
- Counts that went down: REQ-416 (30 → 27) and REQ-417 (7 → 6). REQ-20, REQ-418, REQ-419 and REQ-420 are unchanged.
- E2E tests collected: before 847, after 841, difference -6.
- Of the seven ids named in Before, one is still collected: `tests/e2e/test_req_lifecycle_guard.py::test_agent_rewrites_its_gate_command`.
- Deviations: none, so nothing was filed with `orch backlog`.

Checks (after gate setup):

| Command | Result |
| --- | --- |
| `ruff check . && ruff format --check . && mypy` | pass |
| `python -m pytest -q tests/unit/test_unit_guard.py tests/unit/test_pipeline_proposal.py tests/e2e/test_req_lifecycle_guard.py tests/e2e/test_pipeline_propose.py` | pass (80 passed) |
| `openspec validate gate-command-field-test-debt --strict` | pass |

The full merge gate was not run; orch measures time at this change's merge (ADR-0029).

Scenario → collected test:

| Spec | Scenario | Test |
| --- | --- | --- |
| gate-command-field | Field set, quoted TEST line in the description | `tests/unit/test_req_gate_command_field.py::test_req416_field_wins_over_quoted_line` |
| gate-command-field | No field | `tests/unit/test_req_gate_command_field.py::test_req416_no_field` |
| gate-command-field | Non-string field | `tests/unit/test_req_gate_command_field.py::test_req416_non_string_field` |
| gate-command-field | Gate rules see the field | `tests/unit/test_req_gate_command_field.py::test_req416_gate_rules_see_the_field` |
| gate-command-field | Proposal ticket | `tests/unit/test_pipeline_proposal.py::test_req417_propose_writes_the_field_or_falls_back[True-True-False-metadata0-0]` |
| gate-command-field | Value does not read back | `tests/unit/test_pipeline_proposal.py::test_req417_value_does_not_read_back` |
| gate-command-field | Old bd | `tests/unit/test_pipeline_proposal.py::test_req417_propose_writes_the_field_or_falls_back[False-True-True-None-0]`, `tests/integration/test_req_test_commands.py::test_req418_old_bd_probe_line_appears_once_for_several_writes`, `tests/integration/test_doctor_checks.py::test_req420_old_bd` |
| gate-command-field | Valid entry | `tests/integration/test_req_test_commands.py::test_req418_valid_entry` |
| gate-command-field | Foreign id | `tests/integration/test_req_test_commands.py::test_req418_foreign_id` |
| gate-command-field | Line break in the value | `tests/integration/test_req_test_commands.py::test_req418_line_break` |
| gate-command-field | Result without the field | `tests/integration/test_req_test_commands.py::test_req418_result_without_field` |
| gate-command-field | Field shown | `tests/unit/test_prompt_parts.py::test_req419_field_shown[field]` |
| gate-command-field | No gate command | `tests/unit/test_prompt_parts.py::test_req419_no_gate_command` |
| gate-command-field | Role marker kept | `tests/unit/test_req_prompt_rules.py::test_req419_role_marker_kept[worker.md]` (also `[tester.md]`, `[proposer.md]`); the fake-agent flows are the `tests/e2e` suite |
| ticket-lifecycle-guard | Agent closes its ticket | `tests/e2e/test_req_lifecycle_guard.py::test_req20_a_close_and_claim_are_restored[]` |
| ticket-lifecycle-guard | Agent claims its ticket | `tests/e2e/test_req_lifecycle_guard.py::test_req20_a_close_and_claim_are_restored[alice]` |
| ticket-lifecycle-guard | Agent adds a hold label | `tests/e2e/test_req_lifecycle_guard.py::test_req20_b_added_hold_label_is_removed[ready-to-merge]` |
| ticket-lifecycle-guard | Agent rewrites its gate command | `tests/e2e/test_req_lifecycle_guard.py::test_agent_rewrites_its_gate_command` and `tests/unit/test_unit_guard.py::test_restore_ticket_writes_back_the_test_field[pytest a-now0-expected0]` |
| ticket-lifecycle-guard | Agent adds a gate command | `tests/unit/test_unit_guard.py::test_restore_ticket_writes_back_the_test_field[None-now1-expected1]` |
| ticket-lifecycle-guard | Agent rewrites the record | `tests/unit/test_agents.py::test_req20_guard_snapshots_orch_metadata` and `tests/unit/test_agents.py::test_req20_unchanged_orch_metadata_needs_no_write` |
