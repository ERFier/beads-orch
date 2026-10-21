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

Filled by task 6.1 with the numbers before (develop) and after (this change's branch): wall seconds of the parallel and the serial pass, test count, summed seconds per group, e2e count, and the REQ-report comparison.
