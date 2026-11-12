# ADR-0020: Test tiers and a parallel suite

Status: Accepted · Date: 2026-10-15 · Amended: 2026-10-29 (loop passes in integration tests; see the Amendment section at the end) · Builds on ADR-0004 (stdlib only at runtime, dev tools in the `dev` extra), ADR-0011 (merge gate), ADR-0013 (gate reuse by tree), ADR-0018 (failing test ids from `FAILED`/`ERROR` lines)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Edited in place: 2026-10-29 (beads-orch-cbds, test-harness-hygiene): integration tests may run single loop passes.

## Context

orch's own test suite is the largest cost in this repo's loop (`openspec/changes/test-tiers/proposal.md`, "Why"):

- **Time.** 1937 tests take about 12 min on one core (916 tests, about 4 min, on 2026-10-10). Every merge gate runs all of them. Between agent runs an epic spends about half its wall time in orch's gates (`fiz` 5.1 of 10.1 h, `79i` 4.7 of 6.4 h, `docs/run-statistics.md`). The 40 slowest tests account for only about 210 s; the rest are about 1650 subprocess-heavy tests at about 0.27 s each.
- **No real tiers.** 106 test files sit flat in `tests/` next to `tests/fakes/` (`agent`, `bd`, `bd-go`, `bin`, `openspec`) and `tests/conftest.py` (the `workspace` fixture; `PYTHONPATH` pinned to this checkout's `src`). The only marker is `e2e` (about 620 tests), registered in `pyproject.toml` with `--strict-markers` and set per module by `pytestmark = pytest.mark.e2e`; `tests/test_e2e_marker.py` guards it for `test_flow.py` and `test_lock.py`. Only 8 of 106 files start no subprocess, git or the workspace fixture, so the attempt gate (`-m "not e2e"`) is not fast either.
- **Requirement coverage** (REQ-n of the threat model) can only be read from function names; `test_req_*.py` (39 files, 625 tests) mix tiers.
- **Timing and concurrency tests break gates.** On 2026-10-14, 7 of 11 merge gates of `8ws` and 10 of 24 of `79i` were flaky, caused by two REQ-66 wall-time assertions (fixed by `m0v`). Such tests also break a parallel run.
- **Helper imports.** 30 test modules import from each other or from `conftest` by bare name (`from test_flow import _state_ticket`, `from conftest import ROLES, roles_toml`). This works only while every test file is in one directory on `sys.path`.

This ADR records Decisions 1–5 of `openspec/changes/test-tiers/design.md` (delta spec `test-harness`) and the package layout the architect chose while planning (Decision 3), because design.md's "helper modules stay importable" does not hold as-is. Decisions 6–8 of the design (the slowest tests, the requirement report, prompts and docs) are implementation notes planned from the design.

**Not a contract change.** orch's code, its gate logic, the `orch.toml` keys, the result-file fields, events, kinds and prompt placeholders do not change. Only this repo's test layout, its `dev` extra and the values of its own three gate commands change.

## Decision

### 1. Directories decide the tier; `tests/conftest.py` sets the markers

- **Tiers:**
  - `tests/unit/`: in-process, starts no process (enforced by Decision 2).
  - `tests/integration/`: git, processes, locks and the fakes, but no `orch run` loop.
  - `tests/e2e/`: orch run against a temporary workspace (today's `e2e` meaning).
  - `tests/fakes/` and the shared `tests/conftest.py` stay where they are.
- **Markers** registered in `pyproject.toml` `[tool.pytest.ini_options] markers` (with `--strict-markers` kept): `unit`, `integration`, `e2e`, `serial`, `req(id)`.
- **The tier hook** in `tests/conftest.py`:

  ```python
  @pytest.hookimpl(tryfirst=True)
  def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
      """Add the tier marker from the path and req("REQ-<n>") from the function name."""
  ```

  - Tier = the first directory below `tests/` of `item.path`, if it is `unit`, `integration` or `e2e`; otherwise no tier marker.
  - `req("REQ-<n>")` is added when the function name (`item.originalname`, i.e. without parametrisation) matches `^test_req(\d+)`; `<n>` is the captured digits. A hand-set `req(...)` marker stays allowed.
  - `tryfirst=True` because pytest's own `-m` deselection runs in its `pytest_collection_modifyitems`; the markers must exist before it.
- **Module-level `pytestmark = pytest.mark.e2e` lines are removed.** `tests/test_e2e_marker.py` moves to `tests/unit/` and checks the directory-based marking instead of module attributes.
- `-m "not e2e"` keeps working.

### 2. The unit guard

`tests/unit/conftest.py` has one autouse fixture that, through `monkeypatch` (so it is undone after each test), replaces:

- `subprocess.Popen.__init__` (covers `subprocess.run`, `check_output`, `call`),
- `os.system`,
- `os.posix_spawn`, `os.posix_spawnp`, `os.spawn*` and `os.fork`, each only where the platform has it (`hasattr(os, name)`),

with a function that fails the test with `unit tests may not start processes; move this test to tests/integration`. The guard is scoped to `tests/unit/` by its conftest location and touches no other tier.

### 3. Moving, splitting, and `tests/` as a package

- **Placement:** each file goes to the tier of its most demanding test. A file whose tests clearly fall into two tiers is split into a file of the same basename in each directory (`tests/unit/test_x.py`, `tests/integration/test_x.py`). Test names stay the same, so history stays searchable. Files move with `git mv`.
- **Package layout:** `tests/`, `tests/unit/`, `tests/integration/` and `tests/e2e/` each get an empty `__init__.py`. `tests/fakes/` stays a plain directory (it holds executables, not importable modules).
- **Helper imports use the package path:** `from tests.conftest import ROLES, roles_toml`, `from tests.e2e.test_flow import _state_ticket`. Bare-name imports of a test module or of `conftest` are not allowed.
- **Why packages:** with sibling directories and no `__init__.py`, pytest's default `prepend` import mode
  1. fails collection with "import file mismatch" when two directories hold a file of the same basename (every split file), and
  2. resolves `from conftest import ...` to whichever `conftest.py` was imported last once `tests/unit/conftest.py` exists.

  With the packages, `prepend` puts the repo root (the first directory upwards without `__init__.py`) on `sys.path`, module names become `tests.unit.test_x`, split files may share a basename, and running a single file (`python -m pytest -q tests/unit/test_x.py`) still works. Both failures and the fix were reproduced with pytest 9.1.1.
- `tests/conftest.py` keeps `FAKES` relative to its own location (`Path(__file__).parent / "fakes"`), so the fakes' paths do not change.

### 4. Parallel run with `pytest-xdist`

- `pytest-xdist>=3.5,<4` joins the `dev` extra in `pyproject.toml`. It is a dev tool, which ADR-0004 allows; `dependencies = []` is unchanged and `beads_orch` stays stdlib only.
- Tests share no writable state: each test writes under `tmp_path`, and the fakes write only inside their workspace.
- A test that writes into `tests/fakes` or the checkout (for example the fake-bd build script tests) writes to `tmp_path` instead or gets `serial`.
- Tests of the instance lock, of concurrent orch processes, and any test that measures time get `serial`.
- Wall-clock assertions under 5 s are replaced by `time.process_time` or by input-size growth (as `m0v` did for REQ-66). No test is dropped; each keeps its idea.
- The gate venv `~/.venvs/beads-orch-gate` is updated by hand (a human-task ticket of this change), not by orch: orch never installs packages.

### 5. Gate commands of this repo's `orch.toml`

Verbatim from design Decision 5:

```
test_command         = 'ruff check . && ruff format --check . && python -m pytest -q -n auto -m "not serial" && python -m pytest -q -m serial'
attempt_test_command = 'ruff check . && ruff format --check . && python -m pytest -q -n auto -m "(unit or integration) and not serial" && python -m pytest -q -m "(unit or integration) and serial"'
gate_rerun           = 'ruff check . && ruff format --check . && python -m pytest -q --lf --lfnf=none'
```

- The merge gate runs every tier in parallel, then the `serial` pass; the attempt gate does the same for `unit` and `integration` only.
- `--lf` reads the cache written by both passes, so `gate_rerun` stays serial and narrow.
- Only the values change; the keys and orch's gate logic (ADR-0011, ADR-0013, ADR-0018) are untouched. `TEST:` lines of tickets keep working and stay the planner's choice.

## Rejected alternatives

- **Markers per module, kept by hand** (today's `pytestmark`). They drift, and nothing makes a new file pick one; a directory is visible in every path and in every failing test id (Decision 1).
- **`--import-mode=importlib` without packages.** It avoids the basename clash but fails the same bare-name helper imports (`from conftest import ...`, `from test_flow import ...`), reproduced with pytest 9.1.1 (Decision 3).
- **A separate helper module instead of packages** (moving `ROLES`, `roles_toml`, `_state_ticket` and the like into one importable module next to the tiers). It fixes the helper imports but not the "import file mismatch" of split files with a shared basename, and moves code that belongs with its tests (Decision 3).
- **Only running in parallel, without a `serial` pass.** Lock, concurrency and timing tests would become flaky under load, as REQ-66 showed (Decision 4).
- **Keeping one directory and only adding markers.** Leaves the 91-of-106 subprocess problem unenforced; the attempt gate would not get faster (Decision 2).

## Consequences and risks

- **No change to orch's code, `orch.toml` keys or result files.** No new configuration key, result-file field, event, kind or prompt placeholder. **No migration for other workspaces**; nothing is BREAKING.
- **Stale `TEST:` lines.** `TEST:` lines of open tickets that name `tests/test_x.py` paths go stale after the move. This change runs alone, so none are expected; any found are re-pointed by hand.
- **Risk: moving 106 files conflicts with work in flight.** The change runs alone; with integration branches on (ADR-0019) the move lands in `develop` as one change merge.
- **Risk: hidden shared state shows up only in parallel runs** as new flaky tests. Acceptance includes twenty consecutive parallel runs; a test that fails among them gets `serial` or is fixed.
- **Risk: xdist changes the output** (`[gwN]` prefixes). orch's test-id extraction reads the `FAILED`/`ERROR` summary lines (ADR-0018), which xdist keeps.
- **Risk: a top-level `tests` package installed in the gate venv** (some badly packaged distributions ship one) would shadow this repo's. With `prepend`, the repo root comes first on `sys.path`, so this repo's `tests` wins; a failure would show as an import error at collection, not as wrong results.
- **Trade-off: two passes per gate** (parallel plus serial). The serial pass is small and keeps the concurrency tests honest.
- **Prompts (design Decision 8):** `tester.md` and `worker.md` gain a "Where tests go" rule (unit by default; integration for processes, git or fakes; e2e only for loop behaviour; requirement tests named `test_req<n>_…`; no wall-clock assertions under 5 s), and `planner.md` points `TEST:` lines at the narrowest tier directory or file. First lines and spec headings stay unchanged, so the fake agent is unaffected.
- **Security:** none. No subprocess, git operation, agent-output parsing or plugin loading of orch changes; the unit guard is test-only.
- **No new runtime dependency** (ADR-0004): `pytest-xdist` is a dev tool with an upper bound.

## Implementation guidance

Work packages map to `openspec/changes/test-tiers/tasks.md`. All are test-infrastructure or docs tickets; none is `security-sensitive`.

| File | Change |
|---|---|
| `pyproject.toml` | markers `unit`, `integration`, `e2e`, `serial`, `req(id)`; `pytest-xdist>=3.5,<4` in `dev` |
| `tests/__init__.py`, `tests/unit/__init__.py`, `tests/integration/__init__.py`, `tests/e2e/__init__.py` (new, empty) | package layout (Decision 3) |
| `tests/conftest.py` | `tryfirst` tier hook (Decision 1); `FAKES` relative to `tests/` |
| `tests/unit/conftest.py` (new) | autouse unit guard (Decision 2) |
| `tests/test_*.py` | `git mv` into a tier, split where mixed, `pytestmark = pytest.mark.e2e` removed, helper imports rewritten to `tests.…` |
| `tests/unit/test_e2e_marker.py` | checks directory-based marking |
| `orch.toml` (this repo) | the three commands of Decision 5 |
| `~/.venvs/beads-orch-gate` | `pip install "pytest-xdist>=3.5,<4"` by hand (human task) |

**Proving tests:** `tests/unit/test_e2e_marker.py` asserts that a collected test under each tier directory carries exactly its tier marker, that `test_req12_x` carries `req("REQ-12")`, and that `-m "not e2e"` deselects `tests/e2e/`; a unit test asserts the guard fails `subprocess.run(["true"])` and `os.system("true")` with the message of Decision 2; the full suite passes with both commands of Decision 5, and twenty consecutive parallel runs pass.

**Error paths:** a test starting a process under `tests/unit/` fails with the guard message; an unknown marker fails collection (`--strict-markers`); a bare-name helper import fails collection with `ModuleNotFoundError`, which is the signal to use the `tests.…` path.

## Migration

1. One change; the gate commands switch in the same change, because the old commands keep working throughout (plain `pytest` still runs everything).
2. Before the merge gate with `-n auto` runs, the user installs `pytest-xdist` into `~/.venvs/beads-orch-gate` (human-task ticket).
3. Other workspaces: nothing to do.
4. Rollback: revert the change merge.

## Amendment (2026-10-29, test-harness-hygiene: loop passes in integration tests)

Candidate `beads-orch-cbds`; OpenSpec change `test-harness-hygiene`, design Decision 4.

**Observation.** Decision 2 and the tier lines in the docs say that `tests/integration` runs no loop passes and that `tests/e2e` holds every test that calls `orch run`. The suite does not follow that wording: on `develop` (159cb84), 27 files under `tests/integration` hold 109 calls of `orch run --once`/`--max` or of a background `orch run` that the test interrupts, among them `test_manual_pause`, `test_pool_loop`, `test_ticket_tree`, `test_req_question_triage_flow` and `test_req_empty_branch`. Four of these files also use `approve_and_run` or `approve_all`. `beads-orch-cbds` counted 13 such files when it was filed. This repo's e2e budget is `test_budget_e2e = 5` (ADR-0029), and ADR-0031 left the move or rewrite of these files as a separate item. The tests sit in the right tier for what they show, one rule of one loop pass; the wording is wrong.

**New rule.** The tiers are:

- **Unit** (unchanged): in-process; a test SHALL NOT start a process, and the guard of Decision 2 stays.
- **Integration**: a test MAY start processes, git, the fakes and locks. It MAY run `orch run --once`, `orch run --max <n>` or a background `orch run` that it interrupts, when the behaviour it shows is one rule of a loop pass. Examples that belong here: a gate result, a hold or pause, a config reload, a merge mechanic (`merge_into`, an integration branch, a conflict), the scrubbed agent environment, a stop on Ctrl+C or on `--max`.
- **E2E**: a test drives `orch` against a temporary workspace and takes a ticket or a change through several stages of its lifecycle (dispatch, review, approval, merge, archive), or starts several concurrent orch processes. Examples that belong here: the flow of `tests/e2e/test_flow.py` from dispatch to merge, a change from plan to archive, two orch processes competing for the workspace lock.

The `e2e` marker means "every test in `tests/e2e`"; it no longer describes e2e as "the tests that drive loop passes". The same change adds a harness rule: a helper process that a test races against (for example a lock holder) holds its state until the test releases it, for example by closing its stdin, never for a fixed time.

**Rejected alternatives.**

- **Moving the 27 files to `tests/e2e`.** Far beyond `test_budget_e2e = 5`, and it would put single-rule tests into the tier that should stay small.
- **Rewriting them as in-process loop calls** like `tests/integration/test_approval_merge.py`. 109 calls, many of them showing process behaviour (signals, locks, the scrubbed agent environment, background runs); a rewrite of a large share of the suite with a risk to coverage, not hygiene.
- **A guard that integration tests use no `approve_and_run`/`approve_all`/`cycle`.** Four integration files use them today, so the guard would need moves this change does not make. The boundary stays a judgement, applied by the "Where tests go" block and the tester's and reviewer's checks.

**Consequences.** No test file moves between tiers and no assertion changes. The "Where tests go" block of the bundled prompts stays unchanged: it already says integration only when the behaviour needs a real process, git or a fake, and e2e only for loop behaviour no lower tier can show, which fits the new rule. `docs/development.md`, `docs/agents/implementer.md` and `docs/agents/tester.md` follow the new tier lines. No `orch.toml` key, result-file field, event, kind or prompt placeholder changes; `tests/fakes/` is unchanged; nothing is BREAKING and no workspace needs a migration.
