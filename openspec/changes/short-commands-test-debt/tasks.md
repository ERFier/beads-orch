# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0031-short-commands-test-debt.md` with design Decisions 1–5, their rejected alternatives and the invariants paragraph. Add its line to `docs/decisions.md`.
  - Verify: the ADR follows the format of ADR-0030, names the candidate `beads-orch-wjq6`, and says that the change touches only tests and docs and is not BREAKING.

## 2. Baseline

- [ ] 2.1 On the change branch, before any test edit, record the baseline: `pytest --req-report -q` (the REQ lines), the e2e count (`pytest --collect-only -q -m e2e`), and the number of `orch` processes each test in `tests/integration/test_manual_pause.py`, `tests/e2e/test_openspec.py` and `tests/e2e/test_req_completion_supersede.py` starts. For the process count, a temporary local counter, for example a `sitecustomize` on `PYTHONPATH` that appends one line per `beads_orch` start, is enough; commit nothing of it.
  - Verify: the numbers are written into "Measurements" in `design.md` of this change (no other file).

## 3. Manual pause tests at the right tier

- [ ] 3.1 Reduce `test_req187_c_invalid_bounds_exit_1_and_leave_state` in `tests/integration/test_manual_pause.py` to the three cases of Decision 1 (`--for 0h`, `--for 9d`, `--until 2020-01-01T00:00`). Add every removed value that `test_pause_end` in `tests/unit/test_state.py` lacks (at least `9d` beyond the horizon and an `--until` far in the future) as a case there.
  - Verify: `pytest tests/unit/test_state.py tests/integration/test_manual_pause.py` passes, and every value of the old integration list is a case of exactly one of the two tests.
- [ ] 3.2 Reduce `test_req189_a_c_d_hold_stops_every_start_and_malformed_or_expired_holds_nothing` to the cases `active`, `expired` and `until-garbage` (Decision 1), keeping the assertion that the loop never writes or removes the field. Add any removed value that `test_dispatch_pause_reader` lacks as a case there.
  - Verify: `pytest tests/unit/test_state.py tests/integration/test_manual_pause.py` passes, and every removed value is a case of `test_dispatch_pause_reader`.
- [ ] 3.3 Make `_provider(ws)` read a configured provider from the workspace's `orch.toml` with `tomllib`, without starting a process (Decision 3).
  - Verify: `pytest tests/integration/test_manual_pause.py` passes, including the `unknown` and `valid` cases of `test_pause_command`, and the per-test `orch` start count of 2.1 drops by one for each test that called `_provider`.

## 4. E2e helpers and the added e2e case

- [ ] 4.1 Change `Workspace.cycle` in `tests/conftest.py` so that it calls `approve_all()` without a merge pass in a round followed by another round, and runs one `orch run --once` only when it ends with approvals it recorded and no later pass merged (Decision 2). Raise the `rounds` argument of a calling test only where its unchanged assertions need more passes.
  - Verify: every e2e test that calls `cycle` passes with unchanged assertions (`pytest -m e2e -k "cycle or flow or openspec or pipeline"` and then the full e2e tier), and the `orch` start count per test is lower than in 2.1 for the tests that call `cycle`.
- [ ] 4.2 Apply the same rule to the inline round loops that call `approve_all(merge=True)` in `tests/e2e/test_openspec.py` and `tests/e2e/test_req_completion_supersede.py`. Keep `merge=True` for a loop whose `orch` start count per test does not go down.
  - Verify: both files pass with unchanged assertions. The start counts before and after go into "Measurements".
- [ ] 4.3 Move the case `["approve", "x"]` of `test_req79_req184_e_refused_and_state_untouched` (`tests/e2e/test_req_refusal_guard.py`) into `test_req187_a_f_refusal_loads_no_plugin_and_pause_emits_nothing` in `tests/integration/test_manual_pause.py`, as a parameter of the agent-run case with `req("REQ-184")` (Decision 4). The e2e parametrize keeps its two `unpause` cases.
  - Verify: `pytest tests/e2e/test_req_refusal_guard.py tests/integration/test_manual_pause.py` passes. The approve case still asserts exit 2, the refusal message, empty stdout, an unchanged `state.json` and no plugin loaded. The e2e count is one lower than in 2.1.

## 5. Coverage check

- [ ] 5.1 Run `pytest --req-report -q` again and compare it with 2.1. For each scenario of the capabilities `short-commands`, `manual-pause`, `merge-approval`, `status-report`, `environment-failures`, `dispatcher-lifecycle`, `agent-failure-handling`, `change-integration` and `cli-help` that had a test before, name a test that still shows it.
  - Verify: no REQ id lost its last test. The comparison and any scenario without a test (expected: none) go into "Measurements"; a lost scenario is restored before the next task.

## 6. Integration

- [ ] 6.1 Run the merge gate (`ruff check . && ruff format --check .`, `pytest -q -n auto -m "not serial"` and `pytest -q -m serial`, each with `--junitxml`) on `develop` and on the change branch, back to back on the same machine. Write the results into "Measurements" in this change's `design.md`: the wall seconds of each pass, the test count, the summed seconds per group from `journal.junit_summary`, the e2e count, the REQ-report comparison of 5.1 and the start counts of 4.2. Then run `openspec validate short-commands-test-debt --strict`.
  - Verify: both gate runs pass, the change branch has fewer e2e tests than `develop` and lower summed seconds in `tests/integration` and `tests/e2e`, and `openspec validate short-commands-test-debt --strict` passes.

## Workflow follow-up

- Close the candidate `beads-orch-wjq6` when the change is merged.
- No `orch.toml` change for this repo.
- After the merge, check this change's record in the state's `test_budget`, or the `budget` table of `orch metrics --tests`: `added_s` is expected at or below 0 and `added_e2e` at -1. Compare the next two full merge gates with the 472.3 s of the reference gate R of `short-commands`.
- The integration tests that drive `orch run` loop passes (13 files under `tests/integration`) are a separate backlog item. Weigh them against the e2e budget before moving any of them.
