# Design

## Context

See proposal.md (Why). The current state:

- **106 test files flat in `tests/`,** plus `tests/fakes/` (`agent`, `bd`, `bd-go`, `bin`, `openspec`) and `tests/conftest.py`.
  - `conftest.py` provides the `workspace` fixture (three git repos, fake `bd` and agent on PATH).
  - It also pins `PYTHONPATH` to this checkout's `src` at import (test-harness "Tests exercise the checkout they run from").
- **Markers:** `pyproject.toml` registers only `e2e`, with `--strict-markers`. Modules set `pytestmark = pytest.mark.e2e`, and `tests/test_e2e_marker.py` guards this for `test_flow.py` and `test_lock.py`.
- **Gate commands of this repo (`orch.toml`):**
  - `test_command`: `ruff … && python -m pytest -q`;
  - `attempt_test_command`: `… -m "not e2e"`;
  - `gate_rerun`: `… --lf --lfnf=none`.
- **Duration:** 1937 tests in about 12 min, serially. The slowest test is `test_lock.py::test_four_concurrent_cold_starts` (24 s).
- **Process starts:** only 8 of 106 files do not mention a subprocess, git or the workspace fixture.

## Goals / Non-Goals

**Goals:**
- Merge gate under 5 min and attempt gate under 2 min on the devcontainer, with the same set of tests.
- Tier rules that new tests cannot quietly break.
- Requirement coverage readable without searching names.

**Non-Goals:**
- Dropping or weakening tests. Each test keeps its idea (the ebi.27 rule); only its place, its markers and how it measures time change.
- Changing orch's code or gate logic.
- CI on GitHub beyond the existing workflow.

## Decisions

### 1. Directories decide the tier; `conftest.py` sets the markers

`tests/conftest.py` gets `pytest_collection_modifyitems`, which adds `unit`, `integration` or `e2e` from the first directory below `tests/`, and `req("REQ-n")` from a `test_req(\d+)` name prefix. The markers are registered in `pyproject.toml`: `unit`, `integration`, `e2e`, `serial`, `req(id)`. Module-level `pytestmark = pytest.mark.e2e` lines are removed. `tests/test_e2e_marker.py` moves to `tests/unit` and checks directory-based marking instead.

**Alternative:** markers per module only, as today. Kept by hand, they drift; a directory is visible in every path.

### 2. The unit guard

`tests/unit/conftest.py` has an autouse fixture that replaces `subprocess.Popen.__init__` and `os.system` (and `os.posix_spawn`/`os.spawn*`, `os.fork` where present) with a function that fails the test: "unit tests may not start processes; move this test to tests/integration". It uses `monkeypatch`, so it is undone after each test.

### 3. Moving and splitting

- Each file goes to the tier of its most demanding test.
- A file whose tests clearly fall into two tiers is split into `<name>.py` in two directories. Test names stay the same, so history is still searchable.
- Helper modules imported by tests stay importable through `tests/` being a rootdir package path. `conftest.py` keeps `FAKES` relative to `tests/`.
- Files are moved with `git mv`, so history follows.

### 4. Parallel run with `pytest-xdist`

- `pytest-xdist>=3.5,<4` goes into the `dev` extra.
- Tests must not share writable state. Each test uses `tmp_path`, and the fakes write only inside their workspace.
- Any test that writes into `tests/fakes` or the checkout (for example the fake-bd build script tests) gets `serial` or writes to `tmp_path`.
- Tests of the instance lock and of concurrent orch processes, and any that measure time, get `serial`.
- Wall-clock assertions under 5 s are replaced by `time.process_time` or by input-size growth, as `m0v` did for REQ-66.

### 5. Gate commands (this repo's `orch.toml`)

```
test_command         = 'ruff check . && ruff format --check . && python -m pytest -q -n auto -m "not serial" && python -m pytest -q -m serial'
attempt_test_command = 'ruff check . && ruff format --check . && python -m pytest -q -n auto -m "(unit or integration) and not serial" && python -m pytest -q -m "(unit or integration) and serial"'
gate_rerun           = 'ruff check . && ruff format --check . && python -m pytest -q --lf --lfnf=none'
```

`--lf` reads the cache written by both passes, so the rerun stays serial and narrow. `TEST:` lines of tickets keep working; they are the planner's choice.

### 6. The slowest tests

- `test_four_concurrent_cold_starts` (24 s) is looked at for sleeps and timeouts it can shorten without losing its concurrency claim.
- The 8–10 s flow tests are checked for repeated orch starts that one start could serve.
- No test is removed.

### 7. Requirement report

`pytest --collect-only -q -m req --req-report` (an option added in `conftest.py`) prints one line per REQ id with its test count. It is not a gate, and it is documented in `docs/development.md`.

### 8. Prompts and docs

- **`tester.md`, `worker.md`:** a "Where tests go" rule: unit by default; integration when processes, git or fakes are needed; e2e only for loop behaviour; requirement tests named `test_req<n>_…`; no wall-clock assertions under 5 s.
- **`planner.md`:** `TEST:` lines point at the narrowest tier directory or file.
- First lines and spec headings stay unchanged.
- `docs/development.md` and `docs/agents/tester.md` describe the tiers.
- ADR-0020 "Test tiers and a parallel suite" records Decisions 1–5.

## Risks / Trade-offs

- **[Risk]** Moving 106 files conflicts with work in flight. → This change runs alone. With integration branches on, the move lands in `develop` as one change merge.
- **[Risk]** Hidden shared state shows up only in parallel runs, as new flaky tests. → Twenty consecutive parallel runs are part of acceptance. A test that fails among them gets `serial` or is fixed.
- **[Risk]** `pytest-xdist` changes the output (`[gw0]` prefixes). → orch's test-id extraction reads `FAILED`/`ERROR` summary lines, which xdist keeps.
- **[Trade-off]** Two passes per gate (parallel plus serial). The serial pass is small, and it keeps the concurrency tests honest.

## Migration Plan

- One change.
- The gate commands in `orch.toml` switch in the same change, because the old commands keep working throughout (plain `pytest` still runs everything).
- Rollback: revert the change merge.
