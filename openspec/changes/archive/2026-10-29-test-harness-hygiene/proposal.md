# Proposal

## Why

- **Flaky gates are recorded, but some of their causes are still open.** orch appends an entry to `beads-orch-anb` for each gate that failed and passed on its `gate_rerun`. The ticket holds 14 entries from 2026-10-16 to 2026-10-21, naming eight tests. Checked against `develop` (159cb84), four causes are already fixed, no entry for them came after the fix, and one entry is no flake:
  - `tests/e2e/test_req_lifecycle_guard.py::test_req21_leftovers_then_restore_then_result`: its background helper slept 2 s and could exit before orch looked for leftovers. It now sleeps 600 s (9a7b71d, 2026-10-16).
  - `tests/integration/test_process_group.py::test_group_kills_grandchild_on_timeout` (then `tests/test_process_group.py`): the 1 s timeout could hit before the child recorded the grandchild. c97ab1f (2026-10-16) raised the timeout to 10 s. 83a0d92 (2026-10-29, gate time) lowered it to 3 s, and no gate has run the 3 s form under load yet, so the repeat run of task 5.1 covers it.
  - `tests/e2e/test_doctor.py::test_req123_b_c_doctor_writes_nothing` and `::test_req123_c_plain_doctor_leaves_tmpdir_and_data_dir_alone` (six entries), and `tests/integration/test_throwaway_clone.py::test_body_removes_or_replaces_clone[absent]`: git ≥ 2.47 starts a detached `maintenance run --auto`, which created or removed `.git/objects/maintenance.lock` during a snapshot or an `rmtree`. `tests/conftest.py` now switches off `maintenance.auto` and `gc.auto` for the whole suite (45cfbf7, 2026-10-19).
  - `tests/integration/test_manual_pause.py::test_dispatch_pause_holds_starts_but_merges_continue`: the test rewrote `state.json` in place while `orch run` read it, and `save_state` saw an empty file. The test now writes under the state lock and replaces the file atomically (50ae120, 2026-10-21). Its cases now live in `test_req259_*` and `test_req189_*`.
  - The entry of `beads-orch-2lj7.6` is no flake: its `TEST:` line named a missing file.
- **Two causes are still open:**
  - **The lock holders of `tests/e2e/test_lock.py` hold for a fixed time.** `_HOLDER_SCRIPT` releases the lock after 1.0 s and `_BARE_LOCK_SCRIPT` after 5.0 s. Under load, `orch run --once` reaches its lock after the holder has let go. It then starts normally and exits 0 instead of 2 (`test_second_start_names_holder`, 2026-10-20, twice).
  - **The interrupt handler of `orch run` can deadlock.** `test_flow.py::test_invalid_toml_logs_error_and_loop_continues` (2026-10-20) hung after its first SIGINT, and faulthandler showed `_on_interrupt` → `Event.set` → `Condition.__enter__` while the interrupted main thread was inside the same `Event`'s `wait`. `threading.Event` guards its flag with a non-reentrant `Lock`. A signal handler runs in the main thread between bytecodes. So when the signal arrives while the main thread holds that lock, the handler waits for itself forever. Since 08383bc (2026-10-27) the main thread no longer waits on `_wake`. It still calls `_wake.clear()` in every idle wait and `_wake.set()` after a failed job, so the window is smaller but still there. This is a user-visible defect: Ctrl+C can hang `orch run`.
- **The tier rule and the suite disagree.** The test-harness requirement "Tests are organised in three tiers" says an integration test SHALL NOT drive `orch run` loop passes. On `develop`, 27 files under `tests/integration` hold 109 calls of `orch run --once`/`--max` or of a background `orch run`. `beads-orch-cbds` counted 13 such files when it was filed. Moving them to `tests/e2e` would go far beyond `test_budget_e2e = 5`. Rewriting them as in-process loop calls would rewrite tests of process-level behaviour, such as signals, locks, the agent environment and background runs. ADR-0031 already called that a separate item. The tests are in the right place for what they show, which is one rule of one loop pass. The wording is wrong.
- **No saving is claimed.** This change claims stable gates, not gate time. The check is a repeat run of the named tests (task 5.1).

Candidates: beads-orch-anb, beads-orch-cbds

## What Changes

- **Interrupt handler without a non-reentrant lock** (`loop.py`). On the first interrupt, `_on_interrupt` sets `stop_requested` and writes its line with `os.write`. It no longer calls `_wake.set()`. `idle_wait` already checks `stop_requested[0]` at least every `SLICE_S` (0.25 s), so the stop is seen as soon as before. The second interrupt still raises `KeyboardInterrupt`.
- **Lock holders held by the test** (`tests/e2e/test_lock.py`). `_HOLDER_SCRIPT` and `_BARE_LOCK_SCRIPT` hold the lock until the test closes their stdin. The test closes it after the second `orch run` has returned. Killing the holder (case c) is unchanged.
- **Verification of the fixed causes.** The eight tests named in `beads-orch-anb` run twenty times in a row in the tier pass that failed. The results go into `design.md` ("Measurements").
- **Tier rule follows the suite.** An integration test MAY run `orch run --once`, `orch run --max <n>` or a background `orch run` that it interrupts, when it shows one rule of a loop pass. `tests/e2e` keeps flows that take a ticket or change through several stages of the lifecycle, and runs of several concurrent orch processes. No test file moves.
- **Docs:** an amendment to ADR-0020 and its line in `docs/decisions.md`; the tier lines in `docs/development.md`, `docs/agents/implementer.md` and `docs/agents/tester.md`; one `fixed` fragment for the interrupt hang. The bundled prompts' "Where tests go" block already says "integration only when the behaviour needs a real process, git or a fake", so it stays unchanged.

No new `orch.toml` key, `state.json` field, result-file field, journal field, hook event, kind, label, CLI command or option, environment variable, module of `beads_orch` or dependency. `tests/fakes/` is unchanged. Not BREAKING.

Out of scope:
- Rewriting integration tests as in-process loop calls, or moving them between tiers.
- A mechanical guard for the tier boundary. Integration tests also call `approve_and_run`/`approve_all` (`test_pool_loop`, `test_req_gate_reuse`, `test_req_merge_mechanics`, `test_ticket_tree`), so a guard on helper names would fail on today's suite.
- Other tests with a fixed hold time outside `tests/e2e/test_lock.py`. The implementer records any it notices with `orch backlog`.
- How orch records and routes `gate_rerun` entries.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `dispatcher-lifecycle`: "Graceful shutdown" says that the interrupt handler takes no lock that the interrupted thread may hold.
- `test-harness`: "Tests are organised in three tiers" and "End-to-end tests carry the e2e marker" allow loop passes in integration tests. A new requirement says that a helper process a test races against holds its state until the test releases it.

## Impact

- **Code:** `src/beads_orch/loop.py` (`_on_interrupt`).
- **Tests:** `tests/unit/test_loop_interrupt.py` (new, in process) and `tests/e2e/test_lock.py` (holders). No test is removed or weakened, and no expectation changes.
- **Docs:** `docs/adr/0020-test-tiers-and-a-parallel-suite.md` (amendment), `docs/decisions.md`, `docs/development.md`, `docs/agents/implementer.md`, `docs/agents/tester.md`, `changelog.d/+test-harness-hygiene.fixed.md`.
- **Invariants:** no push, no tag, no new merge path. Hooks still never stop the loop. No `shell=True`. Tests stay offline. The second interrupt still stops every job and reopens its ticket.
