# Proposal

## Why

orch's own test suite has become the largest cost in the loop, and it is not organised for that.

- **Time.** The suite grew from 916 tests (about 4 min, 2026-10-10) to 1937 tests (about 12 min, 2026-10-15) and runs on one core (load about 1.4 on 12 cores). Every merge gate runs all of it. Between agent runs, which is mostly orch's gates, an epic spends about half its wall time: `fiz` 5.1 of 10.1 h, `79i` 4.7 of 6.4 h (`docs/run-statistics.md`). The 40 slowest tests account for only about 210 s. The rest is about 1650 subprocess-heavy tests at about 0.27 s each.
- **No real tiers.** Tests sit flat in `tests/` (106 files) with one marker, `e2e` (about 620 tests). The rest counts as "unit", but 91 of the 106 files start subprocesses, git or the fake `bd`. Nothing enforces what a fast test may do, so the attempt gate (`-m "not e2e"`) is not fast either.
- **Requirement tests are found by file name only.** `test_req_*.py` (39 files, 625 tests) mix tiers. Whether a threat-model requirement (REQ-n) has a test can only be read from function names.
- **Timing and concurrency tests broke the gate.** On 2026-10-14, 7 of 11 merge gates of `8ws` and 10 of 24 of `79i` were flaky. The cause was two REQ-66 wall-time assertions, fixed by `m0v`. More tests of that kind (locks, concurrent orch processes, sleeps) would break a parallel run.

This is candidate `beads-orch-2y9`.

## What Changes

- **Three tiers as directories:** `tests/unit`, `tests/integration` and `tests/e2e`. `tests/fakes` and the shared `tests/conftest.py` stay where they are.
  - **unit:** in-process and no subprocess. A guard in `tests/unit/conftest.py` fails any unit test that starts a process.
  - **integration:** git, processes, locks and fakes, but no `orch run` loop.
  - **e2e:** `orch` run against a temporary workspace, as the `e2e` marker defines today.

  Each test keeps its idea. A file that mixes tiers is split.
- **Markers come from the directory:** `unit`, `integration` and `e2e` are set by `conftest.py` from the test's path. `-m "not e2e"` keeps working.
- **Requirement marker:** `req("REQ-n")` is set automatically from the `test_reqN_…` function-name convention and can be set by hand. A report lists the REQ ids that have tests (`pytest --collect-only -q -m req` plus a small listing option).
- **Parallel suite:** `pytest-xdist` (dev extra, upper bound; allowed for dev tools by ADR-0004).
  - Tests that cannot run in parallel get the marker `serial` and run in a second, serial pass.
  - Wall-time assertions are replaced by CPU time or removed, keeping each test's idea.
- **Gate commands of this repo:**
  - the attempt gate runs unit and integration in parallel;
  - the merge gate runs every tier in parallel plus the serial pass;
  - `gate_rerun` reruns only the failed tests, serially.
- **Slowest tests:** `tests/test_lock.py::test_four_concurrent_cold_starts` (24 s) and the 8–10 s flow tests are looked at individually.
- **Rules for agents:** the tester, worker and planner prompts and `docs/agents/` say which tier a new test belongs in. The default is unit; e2e is only for loop behaviour; requirement tests use the `test_reqN_` names.
- **Targets:** merge gate under 5 min, attempt gate under 2 min, on this devcontainer (12 cores).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `test-harness`:
  - "End-to-end tests carry the e2e marker" becomes directory-based;
  - new requirements for the tiers, the unit guard, the requirement marker, the parallel suite with a serial pass, and the tier rules in agent prompts.

## Impact

- **Tests:** moving all 106 files into the three directories, splitting the mixed files, the unit guard, markers in `tests/conftest.py`, and `tests/test_e2e_marker.py` updated.
- **Dev dependency:** `pytest-xdist` in `[project.optional-dependencies] dev` with an upper bound. The runtime stays dependency-free.
- **Config of this repo:** `orch.toml` `test_command`, `attempt_test_command` and `gate_rerun`.
- **Prompts:** `tester.md`, `worker.md`, `planner.md`; first lines and spec headings are unchanged.
- **Docs:** `docs/development.md` (tiers, markers, parallel run), `docs/agents/` (tester, implementer), and an ADR (ADR-0020) for the layout and gate commands.
- **orch itself:** no code change. It runs whatever the configured gate commands say.
