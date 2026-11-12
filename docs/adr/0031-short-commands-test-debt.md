# ADR-0031: Paying the test debt of the change short-commands

Status: Accepted · Date: 2026-10-21 · Builds on ADR-0020 (test tiers, no wall-clock assertions), ADR-0028 (gate scope; Decision 7: removing, merging or moving a test is judged by coverage; the session template workspace), ADR-0029 (test budget, tier rules in the prompts, format) and ADR-0030 (recorded approvals: `orch approve` records, `orch run` merges at its next pass; `loop.run` runs `_merge_pending_ready` before it dispatches)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Withdrawn: one-off test edits paying one change's test debt; no lasting decision. Edited in place: 2026-10-22 (beads-orch-5qhn.13/.14): Workspace.cycle keeps approve_all(merge=True); D2 narrowed.

## Context

The change `short-commands` (epic `beads-orch-wcsz`, ADR-0030) went over the test budget of beads-orch at its change merge on 2026-10-21. orch filed the candidate `beads-orch-wjq6` (ADR-0029). This ADR records the design of the change `short-commands-test-debt` (`openspec/changes/short-commands-test-debt/`), which takes that candidate.

- **Budget numbers.** The change's full merge gate G (21:08:34) took 579.4 s for 5133 tests. The reference gate R (`beads-orch-pa8e`, 14:05:35) took 472.3 s for 4979 tests. So `added_s` is 107.1, `added_tests` 154 and `added_e2e` 1, against `test_budget_s = 30` and `test_budget_e2e = 5`.
- **Where the time went** (summed test seconds per file, R → G, from the `tests.files` and `tests.groups` summaries in the run journal):
  - `tests/integration` 831 s → 1013 s. The new `tests/integration/test_manual_pause.py` alone takes 109 s for 37 tests. Most of them start one or more `orch` processes, and 12 run a full `orch run --once` pass with a dispatched fake agent.
  - `tests/e2e` 2833 s → 3165 s with one more test. The e2e flows that called `orch approve` now call `Workspace.approve_and_run` (`orch approve`, then `orch run --once`). `Workspace.cycle` and the round loops in `test_openspec.py` and `test_req_completion_supersede.py` call `approve_all(merge=True)`, which starts one more `orch run --once` per round. The biggest increases: `test_flow` +53 s, `test_req_approval_summary` +68 s, `test_req_sendbacks` +41 s, `test_openspec` +38 s, `test_req_completion_supersede` +20 s, `test_req_change_merge` +20 s, `test_req_no_change_after_sendback` +18 s.
  - `tests/unit` 77 s → 83 s (79 more tests). This tier is not the problem.
- **Repeated cases at a higher tier:**
  - `test_req189_a_c_d_hold_stops_every_start_and_malformed_or_expired_holds_nothing` runs 12 `orch run --once` passes, one per `dispatch_pause` value. The unit test `test_dispatch_pause_reader` (`tests/unit/test_state.py`) already checks the same malformed, expired and over-horizon values against `state.dispatch_pause`.
  - `test_req187_c_invalid_bounds_exit_1_and_leave_state` starts 9 × 2 processes for `--for` and `--until` values that `test_pause_end` checks in process against `state.pause_end`.
  - Every `test_manual_pause.py` test that needs a provider name starts an extra `orch pause no-such-provider` process (`_provider`) only to read the name from the error message.
- **The one added e2e test** is the case `["approve", "x"]` of `test_req79_req184_e_refused_and_state_untouched` (`tests/e2e/test_req_refusal_guard.py`). It starts no loop pass. The refusal of `orch pause` inside an agent run is already tested in `tests/integration`.

Facts this ADR fits:

- The merge gate runs `pytest -n auto -m "not serial"` and then `pytest -m serial` (ADR-0020). Its wall time depends on the summed test seconds and on the longest tests. No test that `short-commands` added or changed carries `serial`.
- Tier rules (ADR-0020, ADR-0029): unit by default; integration only for a real process, git or a fake; e2e only for loop behaviour no lower tier can show; one test per behaviour; extend or parametrize instead of copying. ADR-0028 Decision 7: removing, merging or moving a test is judged by coverage.
- `loop.run` runs `_merge_pending_ready` before it dispatches (ADR-0030). A `run --once` pass after an `approve` therefore merges first and then dispatches, as the old `approve` followed by `run --once` did.
- Each `orch` process a test starts pays for the interpreter start, the package import, loading the configuration and the fake `bd` calls of the command. The `workspace` fixture copies a session template (ADR-0028), so starting processes, not building the workspace, is what a test pays for.

## Decision

The change touches **only tests, the test harness and docs**. It adds no `orch.toml` key, state field, CLI command, result field, hook event or module, changes no code under `src/beads_orch`, needs no changelog fragment (nothing changes for users) and is **not BREAKING**.

### 1. A case already shown in process is not repeated through processes (design Decision 1)

The parser and reader cases of `orch pause` and the `dispatch_pause` field stay at the unit tier only. One process-level case per exit path or loop outcome stays.

- `test_req187_c_invalid_bounds_exit_1_and_leave_state` keeps three cases, one per error of `state.pause_end`: a malformed `--for` (`0h`), a `--for` beyond the horizon (`9d`) and an `--until` in the past (`2020-01-01T00:00`). They show that each error exits 1 and leaves the state unchanged. Every other value becomes, or already is, a case of `test_pause_end` in `tests/unit/test_state.py`.
- `test_req189_a_c_d_hold_stops_every_start_and_malformed_or_expired_holds_nothing` keeps three cases: `active` (the hold stops every start), `expired` (no `dispatch resumed`, starts) and one malformed value (`until-garbage`: starts, logged at most once). Each is a different loop outcome. The other malformed shapes are covered by `test_dispatch_pause_reader`; values it lacks are added there. Requirement (d), that the loop never writes or removes the field, stays asserted in all three cases.

Rejected:
- **Keeping every value as a process case "for safety".** The loop reads the field only through `state.dispatch_pause`, so a process case per value tests the reader again, at about 3 s each.
- **Removing the process cases altogether.** Then no test would show that the loop acts on the reader's answer, or that the command's exit code and state follow the parser.

### 2. The e2e round loops merge approvals in their next pass (design Decision 2)

**Amendment 2026-10-22:** The human decisions in `beads-orch-5qhn.13` and `beads-orch-5qhn.14` replace the answers to `beads-orch-5qhn.9` and `beads-orch-5qhn.11`. `Workspace.cycle` keeps `approve_all(merge=True)`. Removing that merge pass raised callers' `orch` start counts (11 → 13 and 14 → 16), because the pass also dispatches and supplies work needed by later flows. `tests/conftest.py` is unchanged against develop's merge base; no new cycle stop rule or callers' `rounds` adjustments are required.

An inline e2e round loop defers merging to its next `orch run --once` only where measurements show fewer process starts. That pass merges first and then dispatches (`loop.run` order); a closing pass merges any approvals still waiting after the last round. Only the loops in `test_wait_is_logged_once_per_descendant_set` (`tests/e2e/test_openspec.py`) and `test_req43_d_the_wait_is_logged_once_over_two_passes` (`tests/e2e/test_req_completion_supersede.py`) dropped `merge=True`, saving one start each. All other inline loops keep their separate merge pass. The tests' assertions stay unchanged.

Rejected:
- **Recording approvals by writing the `approvals` section of `state.json` directly.** That skips `orch approve`, which these flows exist to drive.
- **Calling `cli.main(["approve", ...])` in the test process.** The test process would share orch's module-level configuration (`config.C`) and plugin registry with every later test on the same xdist worker.
- **Demoting the merge-mechanics e2e tests that use `approve_and_run`** (gate reuse, dirty checkout, conflicts) to in-process `_merge_pending_ready` tests now. They are older than `short-commands` and only became slower; demoting them is gate-debt work (ADR-0028) outside this candidate.

### 3. Helpers read fixed data in process (design Decision 3)

`_provider(ws)` in `tests/integration/test_manual_pause.py` no longer starts `orch pause no-such-provider` to read a provider name from the error message. It reads a configured provider from the workspace's `orch.toml` with `tomllib` in the test process. It asserts that the provider is one that `orch pause` accepts: the `valid` case of `test_pause_command` keeps passing with it. The refusal and unknown-provider cases keep their own `orch pause` call, so the message stays tested.

Rejected:
- **Hard-coding the provider name.** The workspace template can change its providers, and the test would then pass a provider that no longer exists.

### 4. The added e2e case moves to the integration refusal test (design Decision 4)

The case `["approve", "x"]` of `test_req79_req184_e_refused_and_state_untouched` starts no loop pass. It shows that `orch approve` inside an agent run exits 2 with the refusal message, leaves an existing `state.json` byte for byte unchanged and loads no plugin. Those are the assertions `test_req187_a_f_refusal_loads_no_plugin_and_pause_emits_nothing` (`tests/integration/test_manual_pause.py`) makes for `orch pause`. That test takes the command as a parameter for the agent-run case (`pause <p> --for 1h` and `approve x`), keeps its REQ-187 name and carries `req("REQ-184")` on the approve case. The e2e parametrize goes back to the two `unpause` cases it had before `short-commands`.

Rejected:
- **Leaving the case in e2e.** It needs a process and a plugin file but no loop pass, so e2e is the wrong tier (ADR-0020).

### 5. Coverage is checked by REQ report and scenario list; numbers are reported (design Decision 5)

Before the first test edit and after the last one, the implementer runs `pytest --req-report -q` and compares the two lists: no REQ id may lose its last test. Every scenario of the nine capabilities that `short-commands` changed (`short-commands`, `manual-pause`, `merge-approval`, `status-report`, `environment-failures`, `dispatcher-lifecycle`, `agent-failure-handling`, `change-integration`, `cli-help`) that had a test before must still map to a named test.

The integration task runs the merge gate's two commands, `-n auto -m "not serial"` and `-m serial`, on `develop` and on the change branch, on the same machine, back to back. It records for both runs, in the change's `design.md` ("Measurements"): the wall seconds of each pass, the test count, the summed seconds per group from the JUnit reports (`journal.junit_summary`), the e2e count, the REQ-report comparison and the `orch` start counts per test. Numbers measured on one machine vary from run to run, so the claim is the difference between two back-to-back runs, not an absolute value. The budget check orch runs at this change's own merge (ADR-0029) is the authoritative check.

Rejected:
- **A test asserting the suite's duration.** Tests assert no wall-clock duration below 5 s (test-harness, ADR-0020), and a suite-level duration would be flaky on every machine.

### Invariants (design "Invariants")

- **Scope:** only tests and docs change; the test harness (`tests/conftest.py`) stays unchanged against develop's merge base. No code under `src/beads_orch` changes, so no behaviour, prompt, configuration or budget changes.
- **Branches move only through `merge_into`:** unchanged; no merge code changes.
- **orch never pushes:** unchanged; no push, no tag.
- **Hooks cannot stop the loop:** unchanged; no event is added or changed.
- **Tests stay offline** with the fakes in `tests/fakes/` and temporary git repos. `tests/fakes/agent` and `tests/fakes/bd` do not change.

### Non-goals

- Changing `orch` behaviour, its prompts, `orch.toml` or the test budget.
- Moving the integration tests that run `orch run` loop passes (13 files under `tests/integration`, most older than `short-commands`) to `tests/e2e`, or rewriting them as in-process loop calls. That adds e2e tests and is a separate backlog item.
- Speeding up tests that `short-commands` neither added nor changed, and the gate debt of the whole suite (ADR-0028 `gate-debt`).

## Consequences and risks

- **Fewer process cases could miss a bug where the loop or the command bypasses the parser or reader.** Each remaining process case passes through the same code path, so a bypass fails at least the kept `active`/`expired`/malformed cases or the bounds cases of Decision 1.
- **Dropping the merge pass in a round loop could change when a merge happens relative to dispatch.** The next round's pass merges before it dispatches (`loop.run` order), so the order stays the same. The tests' assertions are unchanged and must pass unchanged.
- **A round loop may need about as many passes as before, so nothing is saved.** The `orch` start count per test is compared before and after, and such a loop keeps `merge=True`. `Workspace.cycle` keeps its separate merge pass because removing it increased starts.
- **The time saved may be smaller than the 77 s needed to get back within the budget.** The "Measurements" section shows it, and orch's budget check at this change's merge files a new `test-debt` note if this change goes over its own budget. The change adds no test time, so its `added_s` is expected to be negative and its `added_e2e` -1.
- **`Workspace.cycle` keeps its merge pass.** Only inline loops with a measured reduction in starts defer merges to the next pass; other loops retain `approve_all(merge=True)`.
- **No new runtime dependency** (ADR-0004): `tomllib` is used in a test helper only.
- **Security:** none. No subprocess, git operation, agent-output parsing, gate or plugin loading in `src/beads_orch` changes; the threat model is unchanged.

## Implementation guidance

Tasks are in `openspec/changes/short-commands-test-debt/tasks.md`. Files per task:

| File | Change (task) |
|---|---|
| `docs/adr/0031-short-commands-test-debt.md`, `docs/decisions.md` | this ADR and its line (1.1) |
| `openspec/changes/short-commands-test-debt/design.md` | "Measurements" only: baseline, start counts, REQ-report comparison, gate numbers (2.1, 4.2, 5.1, 6.1) |
| `tests/integration/test_manual_pause.py` | `test_req187_c_…` reduced to `0h`, `9d`, `2020-01-01T00:00` (3.1); `test_req189_a_c_d_…` reduced to `active`, `expired`, `until-garbage` (3.2); `_provider(ws)` reads `orch.toml` with `tomllib` (3.3); `test_req187_a_f_…` takes `approve x` with `req("REQ-184")` (4.3) |
| `tests/unit/test_state.py` | removed values added to `test_pause_end` (at least `9d` and an `--until` far in the future) and to `test_dispatch_pause_reader` where missing (3.1, 3.2) |
| `tests/conftest.py` | unchanged against develop's merge base: `Workspace.cycle` keeps `approve_all(merge=True)` (4.1 superseded by the 2026-10-22 amendment) |
| `tests/e2e/test_openspec.py`, `tests/e2e/test_req_completion_supersede.py` | the same rule in the inline round loops where the start count goes down (4.2) |
| `tests/e2e/test_req_refusal_guard.py` | the `["approve", "x"]` case removed; the two `unpause` cases stay (4.3) |
| `src/beads_orch/*`, prompts, templates, `tests/fakes/*`, `docs/extending.md`, `docs/architecture.md`, `changelog.d/` | no change |

**Proving tests:** the edited tests themselves, passing with unchanged assertions; `pytest --req-report -q` before and after (no REQ id loses its last test); the full merge gate on `develop` and the change branch (fewer e2e tests, lower summed seconds in `tests/integration` and `tests/e2e`).

## Migration

1. **Every workspace:** nothing to migrate. No `orch.toml` key, state field, result-file field, command, event or module changes.
2. **This repo:** no `orch.toml` change. Close the candidate `beads-orch-wjq6` when the change is merged, and check its `test_budget` record (`added_s` ≤ 0, `added_e2e` -1).
3. Not BREAKING for `orch.toml` or result files. No changelog fragment.
