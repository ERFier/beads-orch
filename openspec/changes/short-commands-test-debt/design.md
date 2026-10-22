# Design

## Context

- The test budget (ADR-0029) compares the change's last passed full merge gate G with the repo's reference gate R. For `short-commands`, G took 579.4 s and R 472.3 s (`added_s` 107.1, `added_tests` 154, `added_e2e` 1), against `test_budget_s = 30` and `test_budget_e2e = 5`.
- The merge gate runs `pytest -n auto -m "not serial"` and then `pytest -m serial` (ADR-0020). Its wall time depends on the summed test seconds and on the longest tests. No test that `short-commands` added or changed carries `serial`.
- The tier rules (ADR-0020, ADR-0029): unit by default; integration only for a real process, git or a fake; e2e only for loop behaviour no lower tier can show; one test per behaviour; extend or parametrize instead of copying. ADR-0028 Decision 7: removing, merging or moving a test is judged by coverage.
- `short-commands` (ADR-0030) replaced the merge inside `orch approve` with a recorded approval that `orch run` merges at its next pass. The e2e tests that approved and then asserted the merge now start two processes: `Workspace.approve_and_run`, and `approve_all(merge=True)` inside `Workspace.cycle` and the round loops of two e2e files.
- `loop.run` runs `_merge_pending_ready` before it dispatches. A `run --once` pass after an `approve` therefore merges first and then dispatches, as the old `approve` followed by `run --once` did.
- Each `orch` process started by a test pays for the interpreter start, the package import, loading the configuration and the fake `bd` calls of the command. The `workspace` fixture copies a session template (ADR-0028), so starting processes, not building the workspace, is what a test pays for.

## Goals / Non-Goals

**Goals:**
- Recover the test time that `short-commands` added beyond its budget, by tests started at the right tier and by fewer processes.
- Keep every REQ id and every spec scenario that had a test covered by at least one test.
- Bring the number of e2e tests back to that before `short-commands`, or lower.

**Non-Goals:**
- Changing `orch` behaviour, its prompts or the budget.
- Moving the existing integration tests that drive `orch run` to e2e (see the proposal).
- Speeding up tests that `short-commands` neither added nor changed.

## Decisions

### 1. A case already shown in process is not repeated through processes

The parser and reader cases of `orch pause` and the `dispatch_pause` field stay at the unit tier only:
- `test_req187_c_invalid_bounds_exit_1_and_leave_state` keeps three cases, one per error of `state.pause_end`: a malformed `--for` (`0h`), a `--for` beyond the horizon (`9d`) and an `--until` in the past (`2020-01-01T00:00`). They show that each error exits 1 and leaves the state unchanged. Every other value becomes, or already is, a case of `test_pause_end` in `tests/unit/test_state.py`.
- `test_req189_a_c_d_hold_stops_every_start_and_malformed_or_expired_holds_nothing` keeps three cases: `active` (the hold stops every start), `expired` (no `dispatch resumed`, starts) and one malformed value (`until-garbage`: starts, logged at most once). Each of these is a different loop outcome. The other malformed shapes are covered by `test_dispatch_pause_reader`; values it lacks are added there. Requirement (d), that the loop never writes or removes the field, stays asserted in all three cases.

Rejected: keeping every value as a process case "for safety". The loop reads the field only through `state.dispatch_pause`, so a process case per value tests the reader again, at about 3 s each.
Rejected: removing the process cases altogether. Then no test would show that the loop acts on the reader's answer or that the command's exit code and state follow the parser.

### 2. The e2e round loops merge approvals in their next pass

`Workspace.approve_all(merge=True)` starts `orch run --once` right after `orch approve`. In `Workspace.cycle`, and in the round loops of `tests/e2e/test_openspec.py` and `tests/e2e/test_req_completion_supersede.py`, the next round starts with `orch run --once` anyway. That pass merges first and then dispatches (`loop.run` order). These loops therefore call `approve_all()` without `merge` and run one extra `orch run --once` only when the loop ends while approvals it recorded are still waiting: after the last round, or when the loop ends for another reason. The tests' assertions stay unchanged.

The separate merge pass also dispatched, so a round now has one dispatching pass where it had two. `rounds` is a maximum: `cycle` stops at the first round without approvals. A test that needs more passes raises its `rounds` argument, which costs nothing when the loop stops earlier. `Workspace.cycle` always follows this rule (test-harness requirement). An inline round loop in an e2e file whose `orch` start count per test does not go down this way (task 4.2) keeps `merge=True`.

Rejected: recording approvals by writing the `approvals` section of `state.json` directly. That would skip `orch approve`, which these flows exist to drive.
Rejected: calling `cli.main(["approve", ...])` in the test process. The test process would share orch's module-level configuration (`config.C`) and plugin registry with every later test on the same xdist worker.
Rejected: demoting the merge-mechanics e2e tests that use `approve_and_run` (gate reuse, dirty checkout, conflicts) to in-process `_merge_pending_ready` tests now. Those tests are older than `short-commands`. They only became slower, and demoting them is gate-debt work outside this candidate.

### 3. Helpers read fixed data in process

`_provider(ws)` in `tests/integration/test_manual_pause.py` starts `orch pause no-such-provider` only to read a provider name from the error message. Instead it reads a configured provider from the workspace's `orch.toml` with `tomllib` in the test process. It asserts that the provider is one that `orch pause` accepts: the `valid` case of `test_pause_command` keeps passing with it. The refusal and unknown-provider cases keep their own `orch pause` call, so the message stays tested.

Rejected: hard-coding the provider name. The workspace template can change its providers, and the test would then pass a provider that no longer exists.

### 4. The added e2e case moves to the integration refusal test

The case `["approve", "x"]` of `test_req79_req184_e_refused_and_state_untouched` starts no loop pass. It shows that `orch approve` inside an agent run exits 2 with the refusal message, leaves an existing `state.json` byte for byte unchanged and loads no plugin. Those are the same assertions as `test_req187_a_f_refusal_loads_no_plugin_and_pause_emits_nothing` in `tests/integration/test_manual_pause.py` makes for `orch pause`. That test gets the command as a parameter for the agent-run case (`pause <p> --for 1h` and `approve x`), keeps its REQ-187 name and carries `req("REQ-184")` on the approve case. The e2e parametrize goes back to the two `unpause` cases it had before `short-commands`.

Rejected: leaving the case in e2e. It needs a process and a plugin file, but no loop pass, so e2e is the wrong tier (ADR-0020).

### 5. Coverage is checked by REQ report and scenario list, numbers are reported

Before the first test edit and after the last one, the implementer runs `pytest --req-report -q` and compares the two lists: no REQ id may lose its last test. Every scenario of the nine capabilities that `short-commands` changed, and that had a test before, must still map to a named test. The integration task records this in "Measurements" below.

The integration task also runs the merge gate's two commands, `-n auto -m "not serial"` and `-m serial`, on develop and on the change branch, on the same machine, one right after the other. It records for both runs: the wall seconds of each pass, the test count and the summed seconds per group from the JUnit reports (read with `journal.junit_summary`), and the e2e count. Numbers measured on one machine vary from run to run, so the claim is the difference between two runs back to back, not an absolute value. The budget check orch runs at this change's own merge (ADR-0029) is the authoritative check.

Rejected: a test asserting the suite's duration. Tests assert no wall-clock duration below 5 s (test-harness), and a suite-level duration would be flaky on every machine.

## Invariants

The change touches only tests, the test harness and docs. No code under `src/beads_orch` changes. Branches still move only through `merge_into`, orch never pushes, and hooks still cannot stop the loop. The tests stay offline with the fakes.

## Risks / Trade-offs

- [The fewer process cases miss a bug where the loop or the command bypasses the parser or reader] → each remaining process case passes through the same code path, and a bypass would fail at least the kept `active`/`expired`/malformed cases or the two bounds cases.
- [Dropping the merge pass in a round loop changes when a merge happens relative to dispatch] → the next round's pass merges before it dispatches, so the order stays the same. The tests' assertions are unchanged and must pass unchanged.
- [A round loop needs about as many passes as before, so nothing is saved] → the `orch` start count per test is compared before and after (task 4.2), and such an inline loop keeps `merge=True`; for `Workspace.cycle`, only its `rounds` arguments change.
- [The time saved is smaller than the 77 s needed to get back within the budget] → the measurements below show it, and orch's budget check at this change's merge files a new `test-debt` note if this change goes over its own budget. This change adds no test time, so its `added_s` is expected to be negative.

## Measurements

### Baseline (before any test edit)

Measured commit: `a24e8cafa45c638287aee9c441883c2947afb297` (identical to
`feature/short-commands-test-debt`; no test files differed when measured).

- Total collected tests: **5,133**.
- E2e collected tests: **988** (4,145 deselected).
- Process-count selection: **69 passed**; **337** `orch` starts in total.

Collection commands (with this checkout's `src` on `PYTHONPATH`, because the
package is not installed in this environment):

```bash
PYTHONPATH="$PWD/src" python -m pytest -q --collect-only --req-report
PYTHONPATH="$PWD/src" python -m pytest --collect-only -q -m e2e
```

The process counts use the ticket's temporary `/tmp/orch-count/sitecustomize.py`
counter, matching `beads_orch` in `sys.orig_argv[1:3]` and attributing starts to
`PYTEST_CURRENT_TEST` without its phase suffix. `starts.txt` was deleted before
the run and verified nonempty afterward. The run used
`ORCH_TEST_COUNT_FILE=/tmp/orch-count/starts.txt` and
`PYTHONPATH="/tmp/orch-count:$PWD/src"`, with
`CLAUDE_CODE_DISABLE_BACKGROUND_TASKS` unset. It ran the complete files
`tests/integration/test_manual_pause.py`, `tests/e2e/test_openspec.py` and
`tests/e2e/test_req_completion_supersede.py`, all `ws.cycle` callers in
`tests/e2e/test_flow.py` and `tests/e2e/test_speckit.py`, and all three cases of
`tests/e2e/test_req_refusal_guard.py::test_req79_req184_e_refused_and_state_untouched`.
Counts include setup and teardown starts attributed to each test. Zero means the
collected test passed without starting `orch`; it is not an omitted measurement.
The counter and its output are temporary files outside the repository.

| Test id | `orch` starts |
| --- | ---: |
| `tests/integration/test_manual_pause.py::test_pause_command[unknown]` | 2 |
| `tests/integration/test_manual_pause.py::test_pause_command[escape]` | 2 |
| `tests/integration/test_manual_pause.py::test_pause_command[reason]` | 2 |
| `tests/integration/test_manual_pause.py::test_pause_command[agent_run]` | 2 |
| `tests/integration/test_manual_pause.py::test_pause_command[for_and_until]` | 2 |
| `tests/integration/test_manual_pause.py::test_pause_command[bare]` | 2 |
| `tests/integration/test_manual_pause.py::test_pause_command[both]` | 2 |
| `tests/integration/test_manual_pause.py::test_pause_command[valid]` | 2 |
| `tests/integration/test_manual_pause.py::test_handle_unavailable_keeps_active_manual_pause` | 0 |
| `tests/integration/test_manual_pause.py::test_req187_c_invalid_bounds_exit_1_and_leave_state[args0]` | 2 |
| `tests/integration/test_manual_pause.py::test_req187_c_invalid_bounds_exit_1_and_leave_state[args1]` | 2 |
| `tests/integration/test_manual_pause.py::test_req187_c_invalid_bounds_exit_1_and_leave_state[args2]` | 2 |
| `tests/integration/test_manual_pause.py::test_req187_c_invalid_bounds_exit_1_and_leave_state[args3]` | 2 |
| `tests/integration/test_manual_pause.py::test_req187_c_invalid_bounds_exit_1_and_leave_state[args4]` | 2 |
| `tests/integration/test_manual_pause.py::test_req187_c_invalid_bounds_exit_1_and_leave_state[args5]` | 2 |
| `tests/integration/test_manual_pause.py::test_req187_c_invalid_bounds_exit_1_and_leave_state[args6]` | 2 |
| `tests/integration/test_manual_pause.py::test_req187_c_invalid_bounds_exit_1_and_leave_state[args7]` | 2 |
| `tests/integration/test_manual_pause.py::test_req187_c_invalid_bounds_exit_1_and_leave_state[args8]` | 2 |
| `tests/integration/test_manual_pause.py::test_req187_a_f_refusal_loads_no_plugin_and_pause_emits_nothing[True]` | 2 |
| `tests/integration/test_manual_pause.py::test_req187_a_f_refusal_loads_no_plugin_and_pause_emits_nothing[False]` | 2 |
| `tests/integration/test_manual_pause.py::test_req188_b_limit_line_during_manual_pause_changes_nothing` | 1 |
| `tests/integration/test_manual_pause.py::test_req188_b_expired_manual_entry_is_replaced_by_the_limit` | 1 |
| `tests/integration/test_manual_pause.py::test_req188_d_manual_expiry_emits_resumed_and_a_raising_handler_is_survived` | 1 |
| `tests/integration/test_manual_pause.py::test_dispatch_pause_holds_starts_but_merges_continue` | 4 |
| `tests/integration/test_manual_pause.py::test_req189_a_c_d_hold_stops_every_start_and_malformed_or_expired_holds_nothing[active]` | 1 |
| `tests/integration/test_manual_pause.py::test_req189_a_c_d_hold_stops_every_start_and_malformed_or_expired_holds_nothing[expired]` | 1 |
| `tests/integration/test_manual_pause.py::test_req189_a_c_d_hold_stops_every_start_and_malformed_or_expired_holds_nothing[str]` | 1 |
| `tests/integration/test_manual_pause.py::test_req189_a_c_d_hold_stops_every_start_and_malformed_or_expired_holds_nothing[list]` | 1 |
| `tests/integration/test_manual_pause.py::test_req189_a_c_d_hold_stops_every_start_and_malformed_or_expired_holds_nothing[by-int]` | 1 |
| `tests/integration/test_manual_pause.py::test_req189_a_c_d_hold_stops_every_start_and_malformed_or_expired_holds_nothing[reason-none]` | 1 |
| `tests/integration/test_manual_pause.py::test_req189_a_c_d_hold_stops_every_start_and_malformed_or_expired_holds_nothing[since-garbage]` | 1 |
| `tests/integration/test_manual_pause.py::test_req189_a_c_d_hold_stops_every_start_and_malformed_or_expired_holds_nothing[since-naive]` | 1 |
| `tests/integration/test_manual_pause.py::test_req189_a_c_d_hold_stops_every_start_and_malformed_or_expired_holds_nothing[until-garbage]` | 1 |
| `tests/integration/test_manual_pause.py::test_req189_a_c_d_hold_stops_every_start_and_malformed_or_expired_holds_nothing[until-naive]` | 1 |
| `tests/integration/test_manual_pause.py::test_req189_a_c_d_hold_stops_every_start_and_malformed_or_expired_holds_nothing[until-number]` | 1 |
| `tests/integration/test_manual_pause.py::test_req189_a_c_d_hold_stops_every_start_and_malformed_or_expired_holds_nothing[until-horizon]` | 1 |
| `tests/integration/test_manual_pause.py::test_req189_f_reason_with_escape_and_newline_is_one_clean_line_in_log_and_status` | 2 |
| `tests/e2e/test_openspec.py::test_change_is_planned_built_and_archived` | 11 |
| `tests/e2e/test_openspec.py::test_archive_that_drops_the_delta_specs_is_refused` | 7 |
| `tests/e2e/test_openspec.py::test_archive_that_leaves_its_lock_behind_is_refused` | 7 |
| `tests/e2e/test_openspec.py::test_revised_change_is_planned_as_a_delta` | 6 |
| `tests/e2e/test_openspec.py::test_unknown_folder_is_refused` | 1 |
| `tests/e2e/test_openspec.py::test_task_parsing_ignores_the_checkbox_state` | 0 |
| `tests/e2e/test_openspec.py::test_openspec_epic_spec_tasks_line_sends_the_plan_back` | 2 |
| `tests/e2e/test_openspec.py::test_claim_without_a_ticket_is_sent_back_and_fixed_on_retry` | 3 |
| `tests/e2e/test_openspec.py::test_followup_ticket_with_a_spec_tasks_line_covers_its_tasks` | 2 |
| `tests/e2e/test_openspec.py::test_openspec_epic_in_state_tickets_backwards_compat` | 12 |
| `tests/e2e/test_openspec.py::test_change_names_are_safe_for_the_command_line` | 0 |
| `tests/e2e/test_openspec.py::test_template_heading_plan_is_named_after_folder` | 1 |
| `tests/e2e/test_openspec.py::test_archive_waits_for_an_open_ticket_below_the_epic` | 14 |
| `tests/e2e/test_openspec.py::test_epic_stays_open_while_a_late_ticket_appears_after_the_archive` | 23 |
| `tests/e2e/test_openspec.py::test_wait_is_logged_once_per_descendant_set` | 20 |
| `tests/e2e/test_openspec.py::test_plan_labels_its_tickets_and_the_archive_ticket` | 11 |
| `tests/e2e/test_openspec.py::test_failing_label_add_is_logged_and_the_plan_still_closes` | 2 |
| `tests/e2e/test_req_completion_supersede.py::test_req43_a_late_ticket_delays_the_archive_ticket_until_it_is_closed` | 14 |
| `tests/e2e/test_req_completion_supersede.py::test_req43_b_archive_closed_with_an_open_child_leaves_the_epic_open` | 22 |
| `tests/e2e/test_req_completion_supersede.py::test_req43_c_speckit_with_a_late_child_is_not_finished` | 10 |
| `tests/e2e/test_req_completion_supersede.py::test_req43_d_the_wait_is_logged_once_over_two_passes` | 22 |
| `tests/e2e/test_req_completion_supersede.py::test_req43_e_a_record_without_an_epic_keeps_todays_rule` | 11 |
| `tests/e2e/test_req_completion_supersede.py::test_req44_a_changed_task_supersedes_the_old_ticket_and_it_stays_closed` | 5 |
| `tests/e2e/test_req_completion_supersede.py::test_req44_b_the_run_own_plan_ticket_is_still_restored` | 4 |
| `tests/e2e/test_req_completion_supersede.py::test_req44_c_the_rendered_delta_prompt_names_supersede_and_only_the_records_ids` | 4 |
| `tests/e2e/test_flow.py::test_full_flow_from_system_plan_to_merged_work` | 17 |
| `tests/e2e/test_flow.py::test_plan_integrity_end_to_end` | 22 |
| `tests/e2e/test_speckit.py::test_repo_plan_must_account_for_every_task` | 9 |
| `tests/e2e/test_speckit.py::test_folder_with_a_late_child_is_not_finished_until_it_closes` | 10 |
| `tests/e2e/test_req_refusal_guard.py::test_req79_req184_e_refused_and_state_untouched[['unpause']]` | 2 |
| `tests/e2e/test_req_refusal_guard.py::test_req79_req184_e_refused_and_state_untouched[['unpause', 'anthropic']]` | 2 |
| `tests/e2e/test_req_refusal_guard.py::test_req79_req184_e_refused_and_state_untouched[['approve', 'x']]` | 2 |

REQ report (every line from the collection run):

```text
REQ-4 5
REQ-10 11
REQ-11 1
REQ-12 7
REQ-13 13
REQ-14 7
REQ-15 10
REQ-16 5
REQ-17 14
REQ-18 10
REQ-19 12
REQ-20 16
REQ-21 2
REQ-22 13
REQ-24 42
REQ-25 69
REQ-26 7
REQ-27 8
REQ-28 10
REQ-29 5
REQ-30 8
REQ-31 5
REQ-32 21
REQ-33 6
REQ-34 18
REQ-35 22
REQ-36 4
REQ-37 3
REQ-38 6
REQ-39 7
REQ-40 6
REQ-41 7
REQ-42 4
REQ-43 5
REQ-44 3
REQ-45 15
REQ-46 3
REQ-47 11
REQ-48 5
REQ-49 11
REQ-50 3
REQ-51 7
REQ-52 7
REQ-53 6
REQ-55 6
REQ-56 4
REQ-57 2
REQ-58 2
REQ-59 5
REQ-60 3
REQ-61 6
REQ-62 4
REQ-64 2
REQ-65 13
REQ-66 9
REQ-67 3
REQ-68 10
REQ-69 5
REQ-70 4
REQ-71 7
REQ-72 3
REQ-73 5
REQ-74 4
REQ-75 23
REQ-76 3
REQ-77 13
REQ-78 7
REQ-79 8
REQ-80 4
REQ-81 26
REQ-82 5
REQ-83 10
REQ-85 2
REQ-86 3
REQ-87 4
REQ-88 1
REQ-89 10
REQ-90 18
REQ-91 13
REQ-93 4
REQ-94 3
REQ-95 5
REQ-96 6
REQ-97 7
REQ-98 8
REQ-99 19
REQ-100 11
REQ-101 11
REQ-102 6
REQ-103 4
REQ-104 26
REQ-105 5
REQ-106 12
REQ-107 55
REQ-108 62
REQ-109 18
REQ-110 15
REQ-111 5
REQ-112 9
REQ-113 43
REQ-114 102
REQ-115 5
REQ-116 5
REQ-117 4
REQ-118 22
REQ-119 11
REQ-120 42
REQ-121 8
REQ-122 12
REQ-123 4
REQ-124 17
REQ-125 20
REQ-126 9
REQ-127 15
REQ-128 31
REQ-129 7
REQ-130 18
REQ-131 49
REQ-132 26
REQ-133 24
REQ-134 4
REQ-135 6
REQ-136 23
REQ-137 27
REQ-138 7
REQ-139 40
REQ-140 20
REQ-141 57
REQ-142 12
REQ-143 11
REQ-144 15
REQ-145 30
REQ-146 26
REQ-147 7
REQ-148 6
REQ-149 47
REQ-150 34
REQ-151 31
REQ-152 1
REQ-153 49
REQ-154 27
REQ-155 22
REQ-156 83
REQ-157 31
REQ-158 21
REQ-159 19
REQ-160 28
REQ-161 27
REQ-162 19
REQ-163 7
REQ-164 38
REQ-165 10
REQ-166 35
REQ-167 6
REQ-168 6
REQ-169 19
REQ-170 18
REQ-171 9
REQ-172 10
REQ-173 12
REQ-174 26
REQ-175 23
REQ-176 22
REQ-177 10
REQ-178 6
REQ-179 12
REQ-180 65
REQ-181 2
REQ-182 20
REQ-183 26
REQ-184 6
REQ-185 7
REQ-187 14
REQ-188 3
REQ-189 13
REQ-190 5
REQ-191 8
```

### After

Measured on this branch (`feature/short-commands-test-debt` plus the ticket
branch of the measuring task; tickets 5qhn.3, 5qhn.4 and 5qhn.5 merged). Same
commands as the baseline.

- Total collected tests: **5,122** (baseline 5,133, 11 fewer).
- E2e collected tests: **987** (baseline 988, 1 fewer).
- Process-count selection (same eight selectors as the baseline, with the
  renamed refusal test): **54 passed** (baseline 69); **300** `orch` starts in
  total (baseline 337, 37 fewer). Per file, baseline then after:

| File | Tests | `orch` starts before | `orch` starts after |
| --- | ---: | ---: | ---: |
| `tests/integration/test_manual_pause.py` | 37 -> 26 | 59 | 26 |
| `tests/e2e/test_openspec.py` | 17 | 122 | 121 |
| `tests/e2e/test_req_completion_supersede.py` | 8 | 92 | 91 |
| `tests/e2e/test_flow.py` (two cycle callers) | 2 | 39 | 39 |
| `tests/e2e/test_speckit.py` (two cycle callers) | 2 | 19 | 19 |
| `tests/e2e/test_req_refusal_guard.py` (refusal case) | 3 -> 2 | 6 | 4 |
| **Total** | 69 -> 54 | **337** | **300** |

The after counts were measured again with the same counter and the same
procedure. The e2e loops start almost as many processes as before (-2 over the
five round-loop files): the ticket that changed them found that its stop rule
(a quiet round must be confirmed by one more pass) costs back most of the merge
passes it removes, and kept the assertions unchanged. The saving of this change
sits in `test_manual_pause.py` (-33 starts) and in one removed e2e case.

### Coverage comparison

`python -m pytest -q --collect-only --req-report` on this branch lists **177**
REQ lines, the same 177 ids as the baseline. No id lost its last test, and no id
dropped to zero. Exactly three lines differ:

| REQ | before | after | why |
| --- | ---: | ---: | --- |
| REQ-79 | 8 | 7 | the `approve x` case left `test_req79_*_e_refused_and_state_untouched` |
| REQ-187 | 14 | 9 | six invalid-bound cases of `test_req187_c_...` moved to `test_pause_end` |
| REQ-189 | 13 | 4 | nine malformed-hold cases moved to `test_dispatch_pause_reader` |

REQ-184 keeps its 6 tests: its mark moved with the `approve x` case.

Test ids that exist in the baseline collection and not now (21), each with the
test that shows its scenario now (collected with `--collect-only -q` on commit
`a24e8ca` and on this branch, then compared with `comm`):

| Removed or renamed | Scenario | Test that still shows it |
| --- | --- | --- |
| `test_req79_req184_e_refused_and_state_untouched[['approve', 'x']]` | `orch approve` refused in an agent run (exit 2, state unchanged, no plugin) | `tests/integration/test_manual_pause.py::test_req187_a_f_refusal_loads_no_plugin_and_pause_emits_nothing[True-approve]` (carries REQ-184) |
| `test_req79_req184_e_refused_and_state_untouched[['unpause']]`, `[['unpause', 'anthropic']]` | `orch unpause` refused in an agent run | renamed, same cases: `tests/e2e/test_req_refusal_guard.py::test_req79_e_refused_and_state_untouched[['unpause']]`, `[['unpause', 'anthropic']]` |
| `test_req187_a_f_refusal_loads_no_plugin_and_pause_emits_nothing[True]`, `[False]` | `orch pause` refused in an agent run; runs and emits nothing outside it | the same test, ids `[True-pause]` and `[False-pause]` |
| `test_req187_c_invalid_bounds_exit_1_and_leave_state[args3]` (`--for 1.5h`) | invalid `--for` | still `args` of the same test (`--for 0h`, `--for 9d`, `--until 2020-01-01T00:00`) for the exit-1 and state-unchanged path; the value `1.5h` by `tests/unit/test_state.py::test_pause_end[1.5h-None-...]` |
| `[args4]`, `[args5]` (`--until 25:00`, `--until 2026-02-30T10:00`) | invalid `--until` | `tests/unit/test_state.py::test_pause_end` (`25:00`, `2026-02-30T10:00` cases) |
| `[args6]`, `[args7]` (`--for 99999d`, `--for 100000d`) | bounds beyond the horizon | `test_pause_end` (`99999d`, `100000d`, `9d`) |
| `[args8]` (`--until 2099-01-01T00:00`) | `--until` beyond the horizon | `test_pause_end[None-2099-01-01T00:00-...]` (added); the process path stays in the `9d` case |
| `test_req189_a_c_d_hold_stops_every_start_...[str]`, `[list]`, `[by-int]`, `[reason-none]`, `[since-garbage]`, `[since-naive]`, `[until-naive]`, `[until-number]`, `[until-horizon]` | a malformed `dispatch_pause` holds nothing and is logged once | `tests/unit/test_state.py::test_dispatch_pause_reader` (one case each; `until=5` added); the loop outcome stays in `[until-garbage]` of the REQ-189 test |
| `tests/unit/test_state.py::test_dispatch_pause_reader[field15-absent]` | absent field | same test, ids shifted by the added case (`[field16-absent]`) |

The `test_pause_end` and `test_dispatch_pause_reader` ids differ only because
parametrize ids are positional. No scenario of the nine capabilities that had a
test lost it, so no test was restored. Scenarios without a test: none.

### Gate runs

Same machine, one right after the other, baseline tree first. The environment
has no `pytest-xdist` (and the machine was loaded by other work: load average
about 18 on 12 cores), so `-n auto -m "not serial"` was run as one `pytest`
per test file, 12 at a time (`xargs -P 12`), each with `--junitxml`; the files
were merged into one report and read with `journal.junit_summary`. The serial
pass ran `python -m pytest -q -m serial --junitxml=...` as specified. The
"before" tree is `a24e8ca` (the integration base, which already contains the
`short-commands` code), not `develop`, because the test debt is measured
against it. `ruff check . && ruff format --check .` passed on both and took
under a second (cached). Both trees have the same two failures in the parallel
pass, `tests/integration/test_req_agent_env.py::test_req12_b_agent_env_and_c_gate_env`
and `tests/e2e/test_flow.py::test_agent_runs_in_scrubbed_environment`: a real
`bd` in `/usr/local/bin` shadows the fake here (environmental, unrelated to this
change). Everything else passed; the serial pass passed on both.

| | before (`a24e8ca`) | after (this branch) |
| --- | ---: | ---: |
| Wall seconds, parallel pass | 702 | 641 |
| Wall seconds, serial pass | 55 | 55 |
| Tests (parallel + serial) | 5,109 + 24 = 5,133 | 5,098 + 24 = 5,122 |
| E2e tests (parallel + serial) | 977 + 11 = 988 | 976 + 11 = 987 |
| Summed seconds `tests/e2e`, parallel | 5685.0 | 5061.1 |
| Summed seconds `tests/e2e`, serial | 11.7 | 11.8 |
| Summed seconds `tests/integration`, parallel | 1365.0 | 1358.3 |
| Summed seconds `tests/integration`, serial | 40.0 | 40.6 |
| Summed seconds `tests/unit`, parallel | 79.6 | 81.8 |

Summed over both passes: `tests/e2e` 5696.7 -> 5072.9 s (-624 s),
`tests/integration` 1405.0 -> 1398.9 s (-6 s), `tests/unit` 79.6 -> 81.8 s.
This branch has one e2e test fewer, and lower summed seconds in both
`tests/integration` and `tests/e2e`. The summed e2e seconds include the 12-way
parallel load of this run, so they exceed wall time and move with it.

Numbers from one machine vary from run to run (the parallel pass of a heavily
loaded machine most of all); treat them as an indication. The test budget
check at this change's merge is authoritative.
