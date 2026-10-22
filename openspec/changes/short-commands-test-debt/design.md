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

`Workspace.approve_all(merge=True)` starts `orch run --once` right after `orch approve`. The next round also starts with `orch run --once`, which merges first and then dispatches (`loop.run` order). An inline loop may therefore call `approve_all()` and leave the merge to the next pass, with a closing pass if its last round leaves approvals waiting, but only where the measured `orch` start count per test falls.

The human decisions in `beads-orch-5qhn.13` and `beads-orch-5qhn.14` supersede the answers to `beads-orch-5qhn.9` and `beads-orch-5qhn.11` (the questions `5qhn.9`–`5qhn.14`). `Workspace.cycle` keeps `approve_all(merge=True)`: the separate merge pass also dispatches, supplying passes that later flows need. Removing it raised cycle callers' start counts, for example 11 → 13 and 14 → 16. `tests/conftest.py` remains unchanged against develop's merge base. No new cycle stop rule or callers' `rounds` adjustments are required.

Only the inline loops in `test_wait_is_logged_once_per_descendant_set` (`tests/e2e/test_openspec.py`) and `test_req43_d_the_wait_is_logged_once_over_two_passes` (`tests/e2e/test_req_completion_supersede.py`) dropped `merge=True`; each saves one start. Other inline loops keep their separate merge pass because deferring it does not reduce starts. The tests' assertions stay unchanged.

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
- [A round loop needs about as many passes as before, so nothing is saved] → the `orch` start count per test is compared before and after (task 4.2), and such a loop keeps `merge=True`. `Workspace.cycle` keeps its separate merge pass because removing it increased starts.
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
procedure. The e2e saving is two starts: only the two inline loops named in
Decision 2 have a lower start count when they defer merging. Other inline loops
keep `merge=True`, and `Workspace.cycle` keeps its merge pass because it also
supplies dispatch work needed by later flows. The proposed extra confirmation
of a quiet round was dropped; it is not the reason for the small saving.
The saving of this change sits in `test_manual_pause.py` (-33 starts) and in
one removed e2e case.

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

#### Removed, renamed or reassigned test ids

Rebuilt from the baseline parametrization (`a24e8ca`) and the current collection.
Positional ids (`argsN`) of `test_req187_c_invalid_bounds_exit_1_and_leave_state`
were nine at the baseline: `args0` `--for 99999d`, `args1` `--for 100000d`,
`args2` `--for 0h`, `args3` `--for 1.5h`, `args4` `--for 9d`, `args5`
`--until 25:00`, `args6` `--until 2026-02-30T10:00`, `args7` `--until
2020-01-01T00:00`, `args8` `--until 2099-01-01T00:00`. Now three remain:
`args0` `--for 0h`, `args1` `--for 9d`, `args2` `--until 2020-01-01T00:00`.

| Baseline id (input) | Now | Test that still shows the input |
| --- | --- | --- |
| `...invalid_bounds...[args0]` (`--for 99999d`) | id reused for `--for 0h` | `tests/unit/test_state.py::test_pause_end` (`99999d`: beyond the horizon) |
| `[args1]` (`--for 100000d`) | id reused for `--for 9d` | `test_pause_end` (`100000d` in the invalid `--for` list) |
| `[args2]` (`--for 0h`) | id reused for `--until 2020-01-01T00:00` | same integration test `[args0]` (process, exit 1, state unchanged) and `test_pause_end` (`0h`) |
| `[args3]` (`--for 1.5h`) | removed | `test_pause_end` (`1.5h`) |
| `[args4]` (`--for 9d`) | now `[args1]` | same integration test; `test_pause_end` (`9d`, added) |
| `[args5]` (`--until 25:00`) | removed | `test_pause_end` (`25:00`) |
| `[args6]` (`--until 2026-02-30T10:00`) | removed | `test_pause_end` (`2026-02-30T10:00`) |
| `[args7]` (`--until 2020-01-01T00:00`) | now `[args2]` | same integration test; `test_pause_end` (`2020-01-01T00:00`, added) |
| `[args8]` (`--until 2099-01-01T00:00`) | removed | `test_pause_end` (`2099-01-01T00:00`, added); the process path stays in `[args1]` (`9d`) |
| `test_req189_a_c_d_...[str]`, `[list]`, `[by-int]`, `[reason-none]`, `[since-garbage]`, `[since-naive]`, `[until-naive]`, `[until-number]`, `[until-horizon]` | removed | `tests/unit/test_state.py::test_dispatch_pause_reader` (one case each; `until=5` added); the loop outcome stays in `[active]`, `[expired]`, `[until-garbage]` |
| `test_req79_req184_e_refused_and_state_untouched[['approve', 'x']]` | removed | `tests/integration/test_manual_pause.py::test_req187_a_f_refusal_loads_no_plugin_and_pause_emits_nothing[True-approve]` (carries REQ-184) |
| `test_req79_req184_e_...[['unpause']]`, `[['unpause', 'anthropic']]` | renamed `test_req79_e_...` | same cases in `tests/e2e/test_req_refusal_guard.py::test_req79_e_refused_and_state_untouched` |
| `test_req187_a_f_...[True]`, `[False]` | `[True-pause]`, `[False-pause]` | the same test |
| `test_dispatch_pause_reader[field15-absent]` and later ids | shifted by the added `until=5` case | the same test |

Total: 6 removed `argsN` ids plus 3 reassigned, 9 removed REQ-189 ids, 1 removed
refusal id, 2 renamed refusal ids, 2 renamed pause ids, and the shifted ids of
`test_dispatch_pause_reader` (positional only).

#### Scenario-to-test map

Every scenario of the nine capabilities that changed with `short-commands`, with
a test that still asserts its WHEN/THEN on this branch (test bodies read, node
ids checked against the collection). Parametrize ids are omitted where the
whole function shows the scenario.

**test-harness: e2e round loops (this change's delta)**

| Scenario | Test |
| --- | --- |
| Inline loop merges approvals in its next pass | `tests/e2e/test_openspec.py::test_wait_is_logged_once_per_descendant_set`; `tests/e2e/test_req_completion_supersede.py::test_req43_d_the_wait_is_logged_once_over_two_passes` |
| Inline loop keeps its separate merge pass | `tests/e2e/test_req_completion_supersede.py::test_req43_b_archive_closed_with_an_open_child_leaves_the_epic_open` |
| Workspace cycle keeps its merge pass | `tests/e2e/test_openspec.py::test_change_is_planned_built_and_archived` |

These existing flows assert the merge and completion outcomes. The per-test
process-count comparison supplies the evidence for choosing which loops defer
merging; it is a measurement, not a duration or process-count assertion added
to these tests.

**short-commands**

| Scenario | Test |
| --- | --- |
| Approve during a running loop | `tests/integration/test_approve_records.py::test_approve_records_tip_and_changes_nothing_else`; `tests/e2e/test_flow.py::test_approve_during_run_keeps_both_state_changes` |
| A command that would merge | `tests/unit/test_short_commands.py::test_req_short_commands_guard` |
| Doctor with the gate probe | `tests/integration/test_doctor_gate_live.py::test_req121_a_gate_runs_only_with_the_flag` |

**manual-pause**

| Scenario | Test |
| --- | --- |
| Pause until unpaused | `tests/e2e/test_req_pause_loop.py::test_req82_a_only_the_paused_provider_is_skipped`; entry shape `tests/integration/test_manual_pause.py::test_pause_command` |
| Pause for a time | `tests/integration/test_manual_pause.py::test_pause_command`; resume `test_req188_d_manual_expiry_emits_resumed_and_a_raising_handler_is_survived` |
| Unknown provider | `tests/integration/test_manual_pause.py::test_pause_command[unknown]` (exit 1, message, state unchanged, and since this ticket the configured providers named) |
| Quota during a manual pause | `tests/integration/test_manual_pause.py::test_req188_b_limit_line_during_manual_pause_changes_nothing` |
| Maintenance hold | `tests/integration/test_manual_pause.py::test_dispatch_pause_holds_starts_but_merges_continue` |
| Hold ends | `tests/integration/test_manual_pause.py::test_dispatch_pause_holds_starts_but_merges_continue` |
| Status of a manual pause | `tests/integration/test_req_status_text.py::test_status_manual_pauses_and_dispatch_hold` |
| Pause inside an agent run | `tests/integration/test_manual_pause.py::test_req187_a_f_refusal_loads_no_plugin_and_pause_emits_nothing[True-pause]` |

**merge-approval**

| Scenario | Test |
| --- | --- |
| Existing config | `tests/e2e/test_req_approval_policy.py::test_req126_d_bool_modes_behave_as_before_and_leave_no_policy_trace` |
| Invalid mode | `tests/e2e/test_req_approval_policy.py::test_req126_a_an_invalid_require_approval_exits_2_before_any_bd_write` |
| Defaults | `tests/unit/test_config_approval.py::test_defaults_constant` |
| Security-sensitive ticket | `tests/e2e/test_approval_policy.py::test_policy_security_sensitive_ticket_waits_notifies_once_and_approve_merges` |
| Small docs change | `tests/unit/test_approval_decide.py::test_scenario_small_docs_change` |
| Rework raises the score | `tests/unit/test_approval_decide.py::test_scenario_rework_raises_the_score` |
| Score is deterministic | `tests/unit/test_approval_decide.py::test_req127_a_decide_is_pure` |
| Waiting ticket | `tests/integration/test_approval_show.py::test_waiting_ticket_in_status` |
| Summary for a waiting change | `tests/e2e/test_req_approval_summary.py::test_req132_f_titles_stat_and_diff_in_the_prompt_are_cleaned_and_bounded`; pending view `tests/integration/test_approval_show.py::test_pending_done_summary` |
| Summary run fails | `tests/e2e/test_approval_summary.py::test_a_failed_summary_leaves_the_unit_waiting` |
| Approve records and exits | `tests/integration/test_approve_records.py::test_approve_records_tip_and_changes_nothing_else` |
| Not ready | `tests/integration/test_approve_records.py::test_approve_records_tip_and_changes_nothing_else` (not-ready case) |
| Approved ticket merged by the loop | `tests/integration/test_approval_merge.py::test_merged_under_require_approval_consumes_the_entry` |
| Commit after the approval | `tests/integration/test_approval_merge.py::test_agent_commit_after_the_approval_voids_it` |
| Proposal held by the pipeline | `tests/integration/test_approval_merge.py::test_approved_proposal_under_a_pipeline_hold_merges`; `tests/e2e/test_pipeline_propose.py::test_human_chooses_the_batch_then_proposal_waits_for_approve_then_plan` |

**status-report**

| Scenario | Test |
| --- | --- |
| Ticket in review | `tests/integration/test_status_pipeline.py::test_in_review` |
| Ticket waiting for an answer | `tests/integration/test_status_pipeline.py::test_waiting_for_answer` |
| Nothing in flight | `tests/integration/test_status_pipeline.py::test_nothing_in_flight_and_no_state_write` |
| Pipeline summary | `tests/integration/test_status_pipeline.py::test_pipeline_summary` |
| One expedited change | `tests/integration/test_status_pipeline.py::test_one_expedited_change` |
| Merge gate after a review | `tests/integration/test_status_pipeline.py::test_running_merge_marker`; `tests/unit/test_merge_marker.py::test_marker_set_during_merge_and_cleared` |
| Older state file | `tests/integration/test_status_pipeline.py::test_running_older_marker` |
| Approved ticket before the next pass | `tests/integration/test_approval_show.py::test_approved_ticket_in_status_and_pending` |

**environment-failures**

| Scenario | Test |
| --- | --- |
| npm shim on Windows | `tests/integration/test_util.py::test_resolve_cmd_shim_on_windows` (win32 only; unchanged since the baseline) |
| Missing program | `tests/unit/test_util.py::test_sh_missing_program_raises_file_not_found` |
| All present | `tests/e2e/test_preflight.py::test_normal_workspace_logs_bash_once` |
| Missing agent tool | `tests/e2e/test_preflight.py::test_missing_tool_program_exits_2` |
| Shell ignores the working directory | `tests/e2e/test_preflight.py::test_shell_ignores_cwd_exits_2` |
| Configured gate shell | `tests/e2e/test_preflight.py::test_gate_shell_path_is_probed_and_logged_without_bash_on_path` |
| Configured gate shell missing | `tests/e2e/test_preflight.py::test_missing_gate_shell_path_exits_2` |
| Venv activation missing | `tests/e2e/test_flow.py::test_missing_venv_activation_reports_shells_message` |
| Real test failure | `tests/e2e/test_flow.py::test_gate_command_failure_after_setup_counts_attempt` |
| Gate setup fails | `tests/e2e/test_flow.py::test_gate_setup_failure_holds_needs_human_without_attempt` |
| Setup fails at merge | `tests/e2e/test_flow.py::test_merge_gate_setup_failure_keeps_ready_to_merge` |
| Removed command-line option | `tests/e2e/test_flow.py::test_tool_usage_error_goes_to_needs_human` |
| Tool binary missing | `tests/unit/test_failures.py::test_classify_agent_order` (unchanged since the baseline) |
| Main checkout on another branch | `tests/e2e/test_flow.py::test_approve_while_main_on_wrong_branch_still_merges` |
| Target checked out with changes | `tests/e2e/test_flow.py::test_approve_while_main_dirty_holds_ticket` |
| Merge gate cannot start | `tests/e2e/test_flow.py::test_merge_gate_setup_failure_keeps_ready_to_merge` |
| Merge conflict | `tests/e2e/test_flow.py::test_merge_conflict_on_approve_sends_ticket_back` |
| Approve again after the fix | `tests/e2e/test_flow.py::test_approve_while_main_dirty_holds_ticket` |

**dispatcher-lifecycle**

| Scenario | Test |
| --- | --- |
| Second loop | `tests/e2e/test_lock.py::test_second_start_names_holder` |
| Stale lock | `tests/e2e/test_lock.py::test_leftover_files_never_block` |
| One Ctrl+C | `tests/e2e/test_flow.py::test_sigint_one_finishes_ticket_exits_0` |
| Two Ctrl+C | `tests/e2e/test_flow.py::test_sigint_two_aborts_ticket_exits_130` |
| Killed process | `tests/e2e/test_flow.py::test_interrupted_run_recovered_and_orphan_listed` |
| Other in-progress tickets are only reported | `tests/e2e/test_flow.py::test_interrupted_run_recovered_and_orphan_listed` |
| Approve during a run | `tests/e2e/test_flow.py::test_approve_during_run_keeps_both_state_changes` |
| Archive ticket recorded once | `tests/e2e/test_flow.py::test_archive_ticket_created_once_when_approve_saves_concurrently` |
| Pause during a run | `tests/unit/test_state.py::test_req191_concurrent_copies_keep_both`; `tests/integration/test_manual_pause.py::test_dispatch_pause_holds_starts_but_merges_continue` |
| Approval turned off | `tests/e2e/test_flow.py::test_config_reload_merges_pending_ready_to_merge` |
| Broken edit | `tests/e2e/test_flow.py::test_invalid_toml_logs_error_and_loop_continues` |

**agent-failure-handling**

| Scenario | Test |
| --- | --- |
| Session limit during a work run | `tests/e2e/test_flow.py::test_quota_pauses_the_provider_in_work_plan_and_replan` |
| Weekly limit with a date | `tests/unit/test_strategies.py::test_parse_reset` |
| Limit during a review, plan or answer run | `tests/e2e/test_flow.py::test_quota_in_a_review_run_pauses_and_keeps_the_review_open`; `test_quota_in_an_answer_run_keeps_the_answer_ticket_and_its_role` |
| Unknown zone | `tests/unit/test_strategies.py::test_claude_code_unknown_zone` |
| Far-away reset | `tests/unit/test_strategies.py::test_parse_reset` |
| Connection refused twice | `tests/e2e/test_flow.py::test_network_failures_in_a_row_pause_one_then_two_minutes` |
| Socket closed | `tests/unit/test_strategies.py::test_claude_code_sole_line` |
| Connection refused with ECONNREFUSED | `tests/unit/test_strategies.py::test_claude_code_econnrefused_exact` |
| Other provider continues | `tests/e2e/test_req_pause_loop.py::test_req82_a_only_the_paused_provider_is_skipped` |
| Pause ends | `tests/e2e/test_req_pause_loop.py::test_req82_c_expired_pause_dispatches_the_waiting_ticket` |
| Role with an alternative | `tests/e2e/test_flow_tool_lists.py::test_a_paused_first_tool_runs_the_next_without_a_switch_line` |
| All tools paused | `tests/e2e/test_flow_tool_lists.py::test_every_provider_paused_waits_with_one_line_and_costs_nothing` |
| Restart during a pause | `tests/e2e/test_req_pause_loop.py::test_req82_d_a_restart_during_the_pause_keeps_it` |
| Status | `tests/e2e/test_flow.py::test_status_lists_active_pause` |
| Failing hook | `tests/e2e/test_req_provider_pause.py::test_req80_a_c_raising_hooks_leave_pause_ticket_and_loop_unchanged` |
| Unpause while orch runs | `tests/e2e/test_req_pause_loop.py::test_req82_c_removed_pause_dispatches_the_waiting_ticket` |
| Unpause ends a manual pause and the hold | `tests/e2e/test_req_unpause.py::test_req79_d_without_the_variable_unpause_works` |
| Agent ended waiting for background tests | `tests/e2e/test_flow.py::test_unfinished_run_resumes_the_session_without_an_attempt` |
| Result command refused, continuation writes the file | `tests/e2e/test_flow.py::test_answer_continuation_writes_the_result_file_directly` |
| Twice unfinished | `tests/e2e/test_flow.py::test_always_unfinished_is_one_attempt_after_two_starts` |
| Run that asked a question | `tests/e2e/test_flow.py::test_run_that_asks_a_question_is_not_rerun` |
| Timeout without changes | `tests/e2e/test_flow.py::test_timeout_without_changes_is_agent_and_not_rerun` |
| Quota log line | `tests/e2e/test_flow.py::test_quota_pauses_the_provider_in_work_plan_and_replan` |
| Unknown error message | `tests/e2e/test_flow.py::test_agent_classified_failure_counts_attempt` |

**change-integration**

| Scenario | Test |
| --- | --- |
| Existing config without the key | `tests/unit/test_config.py::test_integration_branches_reader` |
| Invalid value | `tests/e2e/test_req_change_integration_names.py::test_invalid_integration_branches_value_fails_status` |
| First ticket of a change | `tests/e2e/test_flow_change_integration.py::test_member_runs_on_integration_branch_and_merges_without_approval` |
| Ticket without a change | `tests/e2e/test_flow_change_integration.py::test_ticket_without_a_change_waits_for_approval_and_merges_into_develop` |
| Reviewed ticket of a change | `tests/e2e/test_flow_change_integration.py::test_member_runs_on_integration_branch_and_merges_without_approval` |
| Prompt base | `tests/e2e/test_flow_change_integration.py::test_worker_prompt_names_the_integration_branch_as_base` |
| Another change landed | `tests/e2e/test_flow_change_integration.py::test_integration_branch_follows_a_base_that_moved` |
| Conflict with the base | `tests/integration/test_req_change_integration_sync.py::test_req105_conflict_holds_dispatch_and_merge_and_notifies_once` |
| One approval per change | `tests/e2e/test_flow_change_integration.py::test_one_approval_merges_the_whole_change_and_closes_the_epic` |
| Change merge gate fails | `tests/e2e/test_flow_change_integration.py::test_failing_change_merge_gate_holds_the_epic_without_reopening_tickets` |
| Change decided by the policy | `tests/e2e/test_approval_policy.py::test_policy_low_score_change_merges_with_the_epic_line` |
| Change merged | `tests/e2e/test_flow_change_integration.py::test_one_approval_merges_the_whole_change_and_closes_the_epic` |

**cli-help**

| Scenario | Test |
| --- | --- |
| Overview lists all subcommands | `tests/unit/test_cli_help.py::test_every_command_and_argument_has_help` |
| Help is required for new options | `tests/unit/test_cli_help.py::test_option_without_help_is_named` |
| Subcommands | `tests/integration/test_completion.py::test_subcommands_scenario` |
| Question ids | `tests/integration/test_completion.py::test_complete_question_ids_skip_answered` |
| No workspace | `tests/integration/test_completion.py::test_complete_outside_a_workspace_prints_nothing` |
| Providers for pause | `tests/integration/test_completion.py::test_complete_paused_prompts_changes_and_unknown`; `test_req190_c_orch_pause_completes_the_providers_value` |

One clause had lost its last assertion: "Unknown provider" says the message names
the configured providers. At the baseline the helper `_provider` read them from
that output, so every test of the file asserted it incidentally; task 3's helper
now reads the TOML instead. This task restored it in the existing case
`test_pause_command[unknown]` (one added assertion, no new test): the printed
provider list contains the configured provider. Scenarios without a test: none.
Known weak spots that are unchanged from the baseline and not caused by this
change: "npm shim on Windows" (win32 only), "Tool binary missing" (unit and
preflight only), "Merge gate cannot start" (a failing `gate_setup`, not a missing
activate file).

### Gate runs

Same machine, baseline then branch, each pass one right after the other, both
trees extracted with `git archive` into fresh directories (a git worktree made
the serial pass about 2.5x slower here, which would have skewed the
comparison), same venv with `pytest-xdist` and `PYTHONPATH=<tree>/src`,
`CLAUDE_CODE_DISABLE_BACKGROUND_TASKS` unset. The "before" tree is
`5bb52d24c4acb7964b0ac9acacf0bee97b52ab4b`, the merge-base of `develop` and
`feature/short-commands-test-debt`, as Decision 5 asks. The "after" tree is this
branch at its commit plus the one-line restored assertion above. Commands:
`ruff check . && ruff format --check .`, `python -m pytest -q -n auto -m "not
serial" --junitxml=<dir>/par.xml` and `python -m pytest -q -m serial
--junitxml=<dir>/serial.xml`. Each report directory was read with
`journal.junit_summary`. Ruff passed on both; every pytest pass passed with no
failure (9 skipped and 1 xfailed in the parallel pass, 1 skipped in the serial
pass, on both trees).

| | before (`5bb52d2`, develop) | after (this branch) |
| --- | ---: | ---: |
| Wall seconds, parallel pass | 672.9 | 682.1 |
| Wall seconds, serial pass | 56.5 | 55.2 |
| Tests (parallel + serial) | 5,109 + 24 = 5,133 | 5,098 + 24 = 5,122 |
| E2e tests (parallel + serial) | 977 + 11 = 988 | 976 + 11 = 987 |
| Summed seconds `tests/e2e`, parallel | 4763.1 | 4338.8 |
| Summed seconds `tests/e2e`, serial | 12.4 | 11.9 |
| Summed seconds `tests/integration`, parallel | 1486.3 | 1259.6 |
| Summed seconds `tests/integration`, serial | 41.7 | 41.0 |
| Summed seconds `tests/unit`, parallel | 120.3 | 120.2 |

Summed over both passes: `tests/e2e` 4775.5 -> 4350.7 s (-425 s, -9%),
`tests/integration` 1528.0 -> 1300.6 s (-227 s, -15%), `tests/unit` unchanged.
This branch has one e2e test fewer and lower summed seconds in both groups. The
parallel wall seconds did not drop (682 against 673, inside the run-to-run
spread): the parallel pass is bound by the longest files (`tests/e2e/test_flow.py`
alone sums to over 700 s on 12 workers), which this change does not touch, so
the saving in summed seconds does not show in the wall time here. The branch's
summed seconds also move with machine load, since the passes ran at different
moments.

Numbers from one machine vary from run to run, so treat them as an indication.
The test budget check at this change's merge is authoritative.
