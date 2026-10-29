# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. This change reserves no ADR number and no REQ id. The tier rule is an amendment of ADR-0020. The interrupt fix is a correctness fix of "Graceful shutdown" (dispatcher-lifecycle, REQ-9 is `obsolete`, "correctness only"). New tests therefore have plain names, not `test_req<n>_…`.

No test is removed, skipped or weakened, and no existing assertion changes. `tests/fakes/` does not change. No e2e test is added.

## 1. Decision record

- [ ] 1.1 Amend ADR-0020 with the tier rule of design Decision 4.
  - Add the section `## Amendment (<date>, test-harness-hygiene: loop passes in integration tests)` at the end of `docs/adr/0020-test-tiers-and-a-parallel-suite.md`. It covers:
    - the observation: 27 files and 109 calls under `tests/integration`, `test_budget_e2e = 5`, and the ADR-0031 note;
    - the new rule with examples on both sides (one loop rule in integration; lifecycle flows and concurrent orch processes in e2e; unit unchanged);
    - the rejected alternatives of Decision 4;
    - that no test moves and the bundled prompts stay unchanged;
    - the candidate `beads-orch-cbds`.
  - Add a dated amendment line for ADR-0020 at the end of `docs/decisions.md`, in the style of the 2026-10-29 ADR-0058 amendment line. It names the candidates `beads-orch-cbds` and `beads-orch-anb` and the interrupt rule of Decision 1 as a correctness fix. It says: no `orch.toml` key, state field, result-file field, journal field, hook event, kind, label, CLI command, module or dependency; `tests/fakes/` unchanged; not BREAKING.
  - Update the tier lines:
    - `docs/development.md`: `tests/integration` "may run single `orch run` passes that show one loop rule"; `tests/e2e` "lifecycle flows over several passes, or concurrent orch processes".
    - `docs/agents/implementer.md` and `docs/agents/tester.md`: the same wording in their "Where tests go" line.
    - Add one sentence to the paragraph on `serial` in `docs/development.md`: a helper process a test races against holds its state until the test releases it.
  - Files: `docs/adr/0020-test-tiers-and-a-parallel-suite.md`, `docs/decisions.md`, `docs/development.md`, `docs/agents/implementer.md`, `docs/agents/tester.md`.
  - Verify: the docs checks pass (unit, including `tests/unit/test_req_index.py`), and so do the doc readers listed in `tests/affected.py` (today `tests/integration/test_extending.py`).
  - TEST: `python -m pytest -q tests/unit tests/integration/test_extending.py`

## 2. Interrupt handler

- [ ] 2.1 Remove the lock-taking call from `_on_interrupt` (design Decision 1).
  - `src/beads_orch/loop.py`: `_on_interrupt` no longer calls `_wake.set()`. Add a comment there with the rule: plain values, `os.write` and the re-entrant `Pool._condition` only. Never `Event.set`/`clear`/`wait`, `Lock.acquire` or `print`. `idle_wait` and the `_wake.set()` after a failed job stay as they are.
  - `tests/unit/test_loop_interrupt.py` (new): run `loop.run(once=True)` in process with the stand-ins of the `world` fixture of `tests/unit/test_loop_stalled_ticket.py`, with two ready tickets A and B. Import the fixture, do not copy it. Wrap `loop.threading.Event` so the test gets the `_wake` instance. In ticket A's behaviour, the test enters `_wake._cond` (the non-reentrant lock the main thread takes in `clear`/`set`). While holding it, it calls the handler from `signal.getsignal(signal.SIGINT)` in a helper thread and joins that thread with a hang deadline of 30 s. Then it releases the lock. The deadline catches a hang and is not a duration assertion. `capfd` captures the handler's `os.write`.
  - Files: `src/beads_orch/loop.py`, `tests/unit/test_loop_interrupt.py`.
  - Verify (unit), test `test_interrupt_handler_returns_while_the_wake_lock_is_held`, scenario "Interrupt while the loop's event lock is held":
    - the handler thread has ended before the test releases the lock;
    - the written line ends with `stopping after A`;
    - `loop.run` returns after A, and the behaviour of a second ready ticket B never runs.
  - Verify (unit, before the fix): with `_wake.set()` still in the handler, the test fails at its deadline. Record this in the ticket's result summary.
  - Verify: the existing interrupt tests pass unchanged: `tests/e2e/test_flow.py -k "interrupt or invalid_toml"` and `tests/integration/test_pool_loop.py`.
  - TEST: `python -m pytest -q tests/unit/test_loop_interrupt.py tests/unit/test_loop_stalled_ticket.py tests/integration/test_pool_loop.py`

## 3. Lock holders

- [ ] 3.1 Hold the lock until the test releases it (design Decision 2).
  - `tests/e2e/test_lock.py`:
    - `_HOLDER_SCRIPT` and `_BARE_LOCK_SCRIPT` block on `sys.stdin.read()` instead of `time.sleep(1.0)` and `time.sleep(5.0)`, then release the lock and exit.
    - `test_second_start_names_holder` and `test_held_empty_file_reports_unknown` start them with `stdin=subprocess.PIPE`. In `finally`, they close `proc.stdin` before `proc.wait(timeout=PROC_DEADLINE)`, and kill on timeout as today.
    - `test_killed_holder_next_start_succeeds` passes `stdin=subprocess.PIPE` too and keeps killing the holder.
    - The assertions stay unchanged.
  - Files: `tests/e2e/test_lock.py`.
  - Verify (e2e, `serial`), scenarios "Slow start of the second orch", "Holder of an empty lock file" and "Assertion fails while the helper holds":
    - the three tests pass;
    - with `_orch` slowed by a `time.sleep(3)` stand-in before the call (a local check, not committed), `test_second_start_names_holder` still sees exit 2;
    - no `python -c` holder process is left after the module (`pgrep -f` check in the ticket's summary).
  - TEST: `python -m pytest -q -m serial tests/e2e/test_lock.py`

## 4. Changelog

- [ ] 4.1 Add the fragment (design Decision 5).
  - `changelog.d/+test-harness-hygiene.fixed.md`: "`orch run` no longer hangs when Ctrl+C arrives while the loop is between two waits."
  - Files: `changelog.d/+test-harness-hygiene.fixed.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment under fixed. `tests/integration/test_extending.py` passes.
  - TEST: `python -m pytest -q tests/integration/test_extending.py`

## 5. Integration

- [ ] 5.1 Check the flaky tests by repetition and run the merge gate (design Decision 3).
  - With `gate_setup` active, run each of these twenty times in a row and count the failures:
    - in the parallel pass `python -m pytest -q -n auto -m "not serial"`, together in one command:
      - `tests/e2e/test_req_lifecycle_guard.py::test_req21_leftovers_then_restore_then_result`
      - `tests/integration/test_process_group.py::test_group_kills_grandchild_on_timeout`
      - `tests/e2e/test_doctor.py::test_req123_b_c_doctor_writes_nothing`
      - `tests/e2e/test_doctor.py::test_req123_c_plain_doctor_leaves_tmpdir_and_data_dir_alone`
      - `tests/integration/test_throwaway_clone.py::test_body_removes_or_replaces_clone`
      - `tests/e2e/test_flow.py::test_invalid_toml_logs_error_and_loop_continues`
      - `tests/integration/test_manual_pause.py`, the successor of `test_dispatch_pause_holds_starts_but_merges_continue`
    - in the serial pass `python -m pytest -q -m serial tests/e2e/test_lock.py`.
  - A failure is fixed in this task by the rule of design Decision 3: wait for an observable event, or hold the helper until the test releases it. Then the twenty runs start again. A cause outside these tests goes to `orch backlog`.
  - Write into "Measurements" in `design.md` (no other file):
    - per group, the pass, the 20 runs and the failures;
    - the result of `pytest --collect-only -q --req-report` on `develop` and on the branch (no REQ id loses its last test);
    - `pytest --collect-only -q tests/e2e` on both (same count).
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest`, the docs build of `test_command`, and `openspec validate test-harness-hygiene --strict`.
  - Files: `openspec/changes/test-harness-hygiene/design.md`, and only the fixes this task needs.
  - Verify: every repeat run passes twenty times, the gate and the docs build pass, and the counts match. No test was skipped, removed or weakened.
  - TEST: `openspec validate test-harness-hygiene --strict`

## Workflow follow-up

- The `close-candidates` step closes `beads-orch-anb` and `beads-orch-cbds` with the change.
- No `orch.toml` change for this repo.
- After the release, check the notes of new flaky-test entries (orch's `gate_rerun` record) for the next five changes. If one of the eight tests appears again, file a bug that links this change. `orch metrics --tests` shows `added_e2e` 0 for this change.
