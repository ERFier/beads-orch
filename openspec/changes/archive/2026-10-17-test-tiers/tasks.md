# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0020-test-tiers-and-a-parallel-suite.md` with design Decisions 1–5 and the rejected alternative (per-module markers). Add its line to `docs/decisions.md`. Verify: the ADR follows the format of ADR-0015.

## 2. Markers and guard

- [ ] 2.1 Register the markers `unit`, `integration`, `e2e`, `serial` and `req` in `pyproject.toml`. Set the tier markers from the directory and `req("REQ-n")` from `test_req<n>` names in `tests/conftest.py`, and add `--req-report` (design Decisions 1 and 7).
  - Verify with tests in `tests/unit`:
    - a test in each directory gets its marker;
    - a `test_req66_x` name gets `req("REQ-66")`;
    - a misspelt marker still fails collection;
    - the report lists REQ-66.
- [ ] 2.2 Add the unit guard in `tests/unit/conftest.py` (Decision 2).
  - Verify: a test under `tests/unit` that calls `subprocess.run` fails with the tier message, and the same call under `tests/integration` passes.

## 3. Moving the tests

- [ ] 3.1 Move the files without process starts into `tests/unit` with `git mv`, splitting files where only some tests start processes (Decision 3).
  - Verify: `pytest tests/unit` passes with the guard on, and the total number of tests in the suite is unchanged.
- [ ] 3.2 Move the remaining non-loop files into `tests/integration`.
  - Verify: `pytest tests/integration` passes, and the total number of tests is unchanged.
- [ ] 3.3 Move the loop-driving files into `tests/e2e`, remove the module-level `pytestmark` lines, and update `tests/test_e2e_marker.py` to check directory-based marking.
  - Verify: `pytest -m e2e` selects the same tests as before the move (compare the collected ids), and the full suite passes.

## 4. Parallel suite

- [ ] 4.1 Add `pytest-xdist` to the `dev` extra with an upper bound. Mark the tests that cannot run in parallel `serial`. Remove wall-clock assertions under 5 s, keeping each test's idea (Decision 4).
  - Verify:
    - `pytest -n auto -m "not serial"` followed by `pytest -m serial` passes 20 times in a row;
    - together the two passes run every collected test once.
- [ ] 4.2 Look at `test_four_concurrent_cold_starts` and the 8–10 s flow tests (Decision 6).
  - Verify: their run time before and after is written in the commit message, and no assertion is removed.
- [ ] 4.3 Switch `test_command`, `attempt_test_command` and `gate_rerun` in this repo's `orch.toml` to Decision 5.
  - Verify: each command passes in a fresh worktree, and the merge gate command takes under 5 min and the attempt gate command under 2 min on the devcontainer. Write the times in the commit message.

## 5. Prompts and docs

- [ ] 5.1 Add the tier rules to `tester.md`, `worker.md` and `planner.md` (Decision 8).
  - Verify: `tests/unit/test_prompts.py` asserts the rule in each rendered prompt, and the fake agent still recognises every role.
- [ ] 5.2 Describe the tiers, markers, parallel run and requirement report in `docs/development.md` and `docs/agents/tester.md`. Add `changelog.d/+test-tiers.changed.md` (the contributor-facing test layout and the dev dependency).
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment.

## 6. Integration

- [ ] 6.1 Run the new merge gate command and `openspec validate test-tiers --strict`.

## Workflow follow-up

- After archive, close `beads-orch-2y9`, and compare merge gate times and `gate_flaky` counts in the next statistics snapshot.
