# Design

## Context

- `beads-orch-anb` collects the gates that failed and then passed on `gate_rerun`. Its 14 entries (2026-10-16 to 2026-10-21) name eight tests. The proposal's Why lists them with the commit that removed each cause. Two causes are still in `develop`: the fixed hold times of the lock holders in `tests/e2e/test_lock.py`, and the `Event.set` in the interrupt handler of `loop.run`.
- `loop.run` installs `_on_interrupt` for SIGINT (and SIGBREAK on Windows). The handler is a closure. It reads `stop_requested`, sets it, calls `_wake.set()`, names the running jobs through `jobs.running()` and writes its line with `os.write`. A comment there already explains why it does not `print`: the handler runs between bytecodes of the main thread, possibly inside the same buffered writer.
- `_wake` is a `threading.Event`. Its `set`, `clear` and `wait` enter a `Condition` built on a non-reentrant `threading.Lock`. The main thread calls `_wake.clear()` at the start of every `idle_wait` and `_wake.set()` after a failed job. No other thread uses `_wake`. `idle_wait` loops on `not _wake.is_set() and not stop_requested[0]`, and `collect` returns at least every `SLICE_S = 0.25` s.
- `jobs.running()` takes `Pool._condition`, a `threading.Condition()` with its default `RLock`. The main thread can re-enter an `RLock` it holds, and a worker thread holds it only for short, non-blocking sections.
- The tier rule (ADR-0020, test-harness "Tests are organised in three tiers") says integration tests run "no `orch run` loop". 27 files under `tests/integration` hold 109 calls of `orch run --once`/`--max` or of a background `orch run`. Among them are `test_manual_pause`, `test_pool_loop`, `test_ticket_tree`, `test_req_question_triage_flow` and `test_req_empty_branch`. Four of them also use `approve_and_run` or `approve_all`. The e2e budget is `test_budget_e2e = 5` (ADR-0029). ADR-0031 left the move or rewrite of these files as a separate item.
- Tier lines: `docs/development.md` ("run no loop passes"), `docs/agents/implementer.md` and `docs/agents/tester.md` ("`tests/e2e` only for `orch run` loop passes or concurrent orch processes"), and the ADR-0020 line in `docs/decisions.md`. The bundled prompts say "integration only when the behaviour needs a real process, git or a fake" and "e2e only for behaviour of the loop that no lower tier can show". That already fits the new rule.

## Goals / Non-Goals

**Goals:**
- `orch run` never hangs in its own interrupt handler.
- The lock tests of REQ-7 no longer depend on how fast orch starts.
- Show by measurement that the eight tests of `beads-orch-anb` pass repeatedly.
- The tier requirement describes the suite as it is and keeps a clear place for e2e.

**Non-Goals:**
- Moving or rewriting integration tests, or a guard for the tier boundary.
- Changing what the first or second interrupt does.
- Gate time. No saving is claimed.
- Fixed hold times in other test files. The implementer records any it notices with `orch backlog`.

## Decisions

### 1. The interrupt handler sets a flag and writes a line, nothing else that locks

`_on_interrupt` no longer calls `_wake.set()`. On the first interrupt it sets `stop_requested[0] = True`, reads the running jobs' names and writes the line `stopping after <names>` (or `stopping`) with `os.write`, as today. On the second it raises `KeyboardInterrupt`, as today. `idle_wait` already ends its loop when `stop_requested[0]` is true, at the latest after one `collect` slice (0.25 s), so the stop takes effect as early as before. `_wake` keeps its other use: the main thread sets it after a failed job.

A comment on the handler states the rule: it may set plain values, call `os.write`, and take only re-entrant locks (`Pool._condition`). It never calls `Event.set`, `Event.clear`, `Lock.acquire` or `print`.

Rejected:
- `threading.Thread(target=_wake.set).start()` from the handler: it starts a thread from a signal handler and only moves the wait elsewhere.
- `signal.set_wakeup_fd` with a self-pipe: more machinery for a wait that already polls every 0.25 s.
- Replacing `_wake` with an `RLock`-based condition: the handler would then re-enter a lock whose protected state the interrupted main thread may be changing.

### 2. Lock holders hold until the test releases them

`_HOLDER_SCRIPT` and `_BARE_LOCK_SCRIPT` in `tests/e2e/test_lock.py` take the lock, print `acquired …` and then block on `sys.stdin.read()`, in place of `time.sleep(1.0)` and `time.sleep(5.0)`. They release the lock (`release()`, or the Windows unlock of the bare script) and exit when stdin reaches end of file. The tests start them with `stdin=subprocess.PIPE`. After the checked `orch run --once` has returned, they close `proc.stdin` and then wait for the holder within `PROC_DEADLINE`, as today. A `finally` closes stdin before waiting, so an assertion failure cannot leave a holder blocked. `test_killed_holder_next_start_succeeds` keeps killing the holder, and closing stdin first is not needed there.

The rule becomes a test-harness requirement: a helper process that a test races against holds its state until the test releases it, never for a fixed time.

Rejected:
- A longer sleep: still a race, only rarer, and every run waits for the full time.
- A lock file the test removes: the lock is an OS lock (`flock`/`msvcrt.locking`), and only the holder process can release it.

### 3. The fixed causes are checked by repetition

The other causes are already fixed in `develop` (proposal, Why). This change checks them and does not touch those tests again. The integration task runs the eight tests twenty times in a row, each in the pass where it failed. That is the parallel pass `-n auto -m "not serial"` for those not marked `serial` and `-m serial` for `test_lock.py`, with `gate_setup` active. The test-harness requirement "The suite runs in parallel with a serial pass" already asks for twenty passing parallel runs.

A failure in this check is fixed in the same task. The fix follows Decision 2: the test waits for an event it can observe, or the helper is held until the test releases it. Then all twenty runs start again. The run counts and failures go into "Measurements" below. `test_group_kills_grandchild_on_timeout` gets one note: its timeout went from 10 s to 3 s on 2026-10-29 (83a0d92), so this is its first check under load at 3 s.

Rejected:
- Marking the tests `serial` or adding retries: that hides a cause instead of removing it.
- A plugin such as `pytest-repeat`: a new dev dependency for one check. A shell loop is enough.

### 4. Integration tests may drive single loop rules through `orch run`

The tier requirement changes as follows:
- An integration test MAY start processes, git, the fakes and locks. It MAY also run `orch run --once`, `orch run --max <n>` or a background `orch run` that it interrupts, when the behaviour it shows is one rule of a loop pass. Examples are a gate, a hold, a config reload, a merge mechanic, the agent environment or a stop.
- An e2e test drives a ticket or a change through several stages of its lifecycle (dispatch, review, approval, merge, archive), or starts several concurrent orch processes.
- A unit test is unchanged.

The marker requirement says "every test in `tests/e2e`" and no longer describes e2e as "the tests that drive loop passes". The "Where tests go" block of the prompts is unchanged. The ADR-0020 amendment records the change, and the doc lines in Context follow it.

Rejected:
- Moving the 27 files to `tests/e2e`: far beyond `test_budget_e2e = 5`. It would also put single-rule tests into the tier that should stay small.
- Rewriting them as in-process loop calls like `tests/integration/test_approval_merge.py`: 109 calls, many of them showing process behaviour (signals, locks, the scrubbed agent environment, background runs). That is a rewrite of a large share of the suite with a risk to coverage, not hygiene.
- A guard that integration tests use no `approve_and_run`/`approve_all`/`cycle`: four integration files use them today, and the guard would need moves this change does not make.

### 5. A fixed fragment, no other user-visible change

The hang on Ctrl+C is the only user-visible effect. `changelog.d/+test-harness-hygiene.fixed.md` says: "`orch run` no longer hangs when Ctrl+C arrives while the loop is between two waits." The tier rule and the test edits are internal.

## Invariants

- No push, no tag, no new merge path. Branches move only through `merge_into`.
- The first interrupt still lets running jobs finish and starts nothing new. The second still stops every job and reopens its ticket without counting an attempt.
- Hooks still never stop the loop. No `shell=True`. Tests stay offline.
- No test is removed, skipped or weakened, and no assertion changes. `pytest --collect-only -q --req-report` lists every REQ id it listed before.

## Risks / Trade-offs

- **The handler still takes `Pool._condition`.** It is an `RLock`, so the main thread can re-enter it. A worker thread holds it only briefly and never waits on the main thread inside it. The new unit test holds the `_wake` lock, not the pool lock. Mitigation: the comment of Decision 1 names the pool lock as the one allowed lock.
- **The tier boundary is a judgement, not a check.** Without a guard, a near-flow can land in integration. Mitigation: the "Where tests go" block and the tester's review already apply "one test per behaviour" and "e2e only for loop behaviour no lower tier can show". The amendment gives examples on both sides.
- **Twenty runs do not prove stability.** They lower the chance of a missed flake. orch keeps recording `gate_rerun` entries, so a recurrence shows up again.

## Measurements

Measured on 2026-10-29 with the gate setup active, 6 CPUs, each group in a shell loop that counts failures.

| Group | Pass | Runs | Failures |
|---|---|---|---|
| `test_req21_leftovers_then_restore_then_result`, `test_group_kills_grandchild_on_timeout` (3 s timeout), `test_req123_b_c_doctor_writes_nothing`, `test_req123_c_plain_doctor_leaves_tmpdir_and_data_dir_alone`, `test_body_removes_or_replaces_clone`, `test_invalid_toml_logs_error_and_loop_continues`, `tests/integration/test_manual_pause.py` (39 tests per run) | `python -m pytest -q -n auto -m "not serial"` | 20 in a row | 0 |
| `tests/e2e/test_lock.py` (9 passed, 1 skipped per run) | `python -m pytest -q -m serial` | 20 in a row | 0 |

No test needed a fix, so no group restarted.

Collection comparison (`develop` against the branch):
- `pytest --collect-only -q --req-report`: the 307 REQ rows (id and test count) are identical, so no REQ id loses its last test. Total collected: 7124 on `develop`, 7125 on the branch; the one extra test comes from another change already merged into the branch, not from this check.
- `pytest --collect-only -q tests/e2e`: 838 tests on both.
