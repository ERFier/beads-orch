# Proposal

## Why

- **The change `short-commands` (epic `beads-orch-wcsz`) went over the test budget of beads-orch at its change merge on 2026-10-21.** Its full merge gate G (21:08:34, 579.4 s, 5133 tests) took 107.1 s longer than the reference gate R (`beads-orch-pa8e`, 14:05:35, 472.3 s, 4979 tests). The budget is `test_budget_s = 30` and `test_budget_e2e = 5`. The change added 154 tests and 1 e2e test. orch filed the candidate `beads-orch-wjq6` (ADR-0029).
- **Where the time went** (summed test seconds per file, R → G, from the `tests.files` and `tests.groups` summaries in orch's run journal):
  - `tests/integration` 831 s → 1013 s. The new `tests/integration/test_manual_pause.py` alone takes 109 s for 37 tests. Most of them start one or more `orch` processes, and 12 run a full `orch run --once` pass with a dispatched fake agent.
  - `tests/e2e` 2833 s → 3165 s with one more test. The e2e flows that called `orch approve` now call `Workspace.approve_and_run` (`orch approve`, then `orch run --once`), and `Workspace.cycle` and the loops in `test_openspec.py` and `test_req_completion_supersede.py` call `approve_all(merge=True)`, which starts one more `orch run --once` per round. The biggest increases: `test_flow` +53 s, `test_req_approval_summary` +68 s, `test_req_sendbacks` +41 s, `test_openspec` +38 s, `test_req_completion_supersede` +20 s, `test_req_change_merge` +20 s, `test_req_no_change_after_sendback` +18 s.
  - `tests/unit` 77 s → 83 s (79 more tests); this tier is not the problem.
- **Some of the added tests repeat a case at a higher tier.**
  - `test_req189_a_c_d_hold_stops_every_start_and_malformed_or_expired_holds_nothing` runs 12 `orch run --once` passes, one for each `dispatch_pause` value. The unit test `test_dispatch_pause_reader` in `tests/unit/test_state.py` already checks the same malformed, expired and over-horizon values against `state.dispatch_pause`.
  - `test_req187_c_invalid_bounds_exit_1_and_leave_state` starts 9 × 2 processes for `--for` and `--until` values that `test_pause_end` checks in process against `state.pause_end`.
  - Every `test_manual_pause.py` test that needs a provider name starts an extra `orch pause no-such-provider` process (`_provider`) only to read the name from the error message.
- **The one added e2e test** is the case `["approve", "x"]` of `test_req79_req184_e_refused_and_state_untouched` in `tests/e2e/test_req_refusal_guard.py`. It starts no loop pass. The refusal of `orch pause` inside an agent run is already tested in `tests/integration`.

Candidates: beads-orch-wjq6

This change takes the candidate `beads-orch-wjq6` (test debt of the change `short-commands`).

Out of scope:
- Moving the integration tests that run `orch run` loop passes (13 files under `tests/integration`, most of them older than `short-commands`) to `tests/e2e`, or rewriting them as in-process loop calls. Doing that would add e2e tests and is tracked as a separate backlog item.
- Reducing the cost of tests that `short-commands` did not add or change, and the gate debt of the whole suite (ADR-0028 `gate-debt`).
- Any change to `orch` behaviour, the prompts, `orch.toml` or the test budget itself.

## What Changes

- **Repeated cases move down to the lowest tier that shows them.** A value that a unit test already checks against the parser or reader in process is not run again through `orch` processes. One process-level case per exit path or loop outcome stays.
- **Selected inline e2e round loops start fewer processes.** The loops in `tests/e2e/test_openspec.py` and `tests/e2e/test_req_completion_supersede.py` defer merging to their next pass, with a closing pass for approvals still waiting, only where measurements show fewer starts. Other inline loops retain `merge=True`. `Workspace.cycle` keeps `approve_all(merge=True)` because its merge pass also supplies dispatch work needed by later flows; removing it increased callers' start counts (11 → 13 and 14 → 16).
- **Test helpers stop starting processes to learn fixed data.** The provider name comes from the workspace configuration, read in the test process.
- **The added e2e case moves to `tests/integration`.** It joins the existing refusal test of `orch pause` inside an agent run.
- **Coverage is kept.** Every REQ id that `pytest --req-report` lists before the change keeps at least one test, and every scenario of the capabilities `short-commands`, `manual-pause`, `merge-approval`, `status-report`, `environment-failures`, `dispatcher-lifecycle`, `agent-failure-handling`, `change-integration` and `cli-help` that had a test keeps one.
- **The result is measured and reported.** Gate time and test counts, before and after, go into this change's `design.md` (section "Measurements").

No new `orch.toml` key, state field, CLI command, result field, hook event or module. No change to `src/beads_orch`. Not BREAKING. No changelog fragment, because nothing changes for users.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `test-harness`: a case already checked at a lower tier is not repeated through processes, and inline e2e round loops defer merging to their next pass only where that reduces measured process starts; otherwise they keep a separate merge pass. `Workspace.cycle` keeps its merge pass.

## Impact

- **Tests only:**
  - `tests/integration/test_manual_pause.py` (fewer process cases, provider read in process);
  - `tests/unit/test_state.py` (cases added to `test_pause_end` where an integration case moves down);
  - the round loops in `tests/e2e/test_openspec.py` and `tests/e2e/test_req_completion_supersede.py`;
  - `tests/e2e/test_req_refusal_guard.py`, and the integration refusal test it moves to.
- **Harness:** `tests/conftest.py` is unchanged against develop's merge base; `Workspace.cycle` keeps `approve_all(merge=True)`.
- **Docs:** ADR-0031 and its line in `docs/decisions.md`.
- **Invariants:** unchanged. The change touches no code under `src/beads_orch`, so no push, no tag, no branch move and no hook behaviour changes. Tests stay offline.
