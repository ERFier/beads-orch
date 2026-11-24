# test-harness Specification

## Purpose
Defines the offline environment of orch's own test suite: the fakes that stand in for `bd`, the coding agent and `openspec`, how they are provided per platform, and how committed fake binaries stay in sync with their source.

## Requirements

### Requirement: Tests run offline with fakes on PATH
The test suite SHALL start `bd`, the coding agent and `openspec` by name through PATH, as orch does in production. The suite SHALL NOT need a real model, a real Beads database, network access or a Go toolchain. Only tests of the Go build script itself MAY require Go and SHALL skip with a stated reason when it is missing.

#### Scenario: Fresh checkout without Go
- **WHEN** a developer runs `pip install -e ".[dev]"` and `pytest` on a supported platform without Go installed
- **THEN** every test of orch's behaviour runs with the fakes and none of them is skipped
- **AND** only the build script's own tests are skipped, with the reason "Go toolchain not installed"

### Requirement: Native fake bd on supported platforms
On `windows/amd64`, `linux/amd64`, `linux/arm64` and `darwin/arm64`, the fake `bd` that tests and orch start SHALL be a committed native binary. It SHALL be started as a single process, without an interpreter or launcher.

#### Scenario: Windows test run
- **WHEN** the suite runs on `windows/amd64`
- **THEN** `bd` resolves to the committed `bd.exe` for that platform
- **AND** a `bd` call starts no Python process

#### Scenario: Binary shared across tests
- **WHEN** two tests each create a workspace
- **THEN** both use the same binary from the repository
- **AND** each workspace keeps its own data through `BEADS_DIR`

### Requirement: Python fake as fallback
The suite SHALL use the Python fake `bd` when no binary exists for the current platform, or when the environment variable `ORCH_TEST_FAKE_BD=python` is set.

#### Scenario: Unsupported platform
- **WHEN** the suite runs on `darwin/amd64`
- **THEN** `bd` resolves to the Python fake and all tests pass

#### Scenario: Forced fallback
- **WHEN** `ORCH_TEST_FAKE_BD=python` is set on a supported platform
- **THEN** `bd` resolves to the Python fake

### Requirement: Both fakes behave identically
For every command the Python fake supports, the native fake SHALL produce the same exit code, the same parsed JSON output and the same resulting `db.json` content, including the order of issues.

#### Scenario: Same command sequence on both fakes
- **WHEN** the same sequence of `create` (with and without `--parent`), `show`, `update --status`, `close`, `label add/remove`, `dep add` (with and without `--type`), `remember`, `memories`, `ready` and `list` runs against each fake in a separate `BEADS_DIR`
- **THEN** every output, parsed as JSON, is equal between the fakes
- **AND** both `db.json` files are equal when parsed

#### Scenario: Unknown issue
- **WHEN** `bd show <id>` is called for an id that does not exist
- **THEN** both fakes exit with code 1

#### Scenario: Issue order
- **WHEN** issues are created in the order A, B, C with equal priority
- **THEN** `bd ready` and `bd list` return them in creation order on both fakes

### Requirement: Fake binaries match their source
The repository SHALL record a hash of the native fake's source next to the binaries. The suite SHALL fail when the recorded hash differs from the current source, and the failure message SHALL name the command that rebuilds the binaries.

#### Scenario: Source changed without rebuild
- **WHEN** a developer edits the Go source of the fake `bd` and runs `pytest` without rebuilding
- **THEN** the freshness test fails and names the build command

#### Scenario: Rebuilt binaries
- **WHEN** the build command was run after the edit
- **THEN** the freshness test passes

### Requirement: Runtime package stays dependency-free
The `beads_orch` package SHALL have no runtime dependencies. Tools needed only to develop or test orch, including a Go toolchain for the test fakes, SHALL NOT become requirements for installing or running `orch`.

#### Scenario: Installing orch
- **WHEN** `beads-orch` is installed without extras
- **THEN** no Python package and no Go toolchain is required

### Requirement: Tests exercise the checkout they run from
Every `beads_orch` process the test suite starts, directly or through the fakes and the `orch-agent` wrapper, SHALL import `beads_orch` from the `src` directory of the checkout that holds the running tests. This SHALL hold regardless of the working directory of the process, a relative or missing `PYTHONPATH` in the gate command, and an installed or editable `beads-orch` in the interpreter's environment.

#### Scenario: Gate with a relative PYTHONPATH
- **WHEN** the suite runs in a ticket worktree with `PYTHONPATH=src python -m pytest` and the interpreter has an editable install pointing to another checkout
- **THEN** a flow test's `python -m beads_orch` imports `beads_orch` from the worktree's `src`

#### Scenario: Plain pytest
- **WHEN** a developer runs `pytest` in a checkout without setting `PYTHONPATH`
- **THEN** the orch processes the tests start import `beads_orch` from that checkout's `src`

#### Scenario: Guard test
- **WHEN** the suite runs
- **THEN** a test starts `python -m beads_orch` from a temp workspace and fails, naming both paths, if the imported module's file is not under this checkout's `src`

### Requirement: End-to-end tests carry the e2e marker
The test suite SHALL register a pytest marker `e2e` in `pyproject.toml`. The marker SHALL be set on every test in `tests/e2e`. It SHALL be set from the directory, not per module. `pytest -m "not e2e"` SHALL run every other test, and `pytest` without `-m` SHALL keep running all tests. An unregistered marker SHALL fail the run (`--strict-markers`).

#### Scenario: Fast selection
- **WHEN** a developer runs `pytest -m "not e2e"`
- **THEN** no test under `tests/e2e` runs, and the unit tests of the gate, the config and the prompts do

#### Scenario: Full suite unchanged
- **WHEN** a developer runs `pytest`
- **THEN** the same tests run as before the tiers were introduced

#### Scenario: Misspelt marker
- **WHEN** a test is marked `@pytest.mark.e2e2`
- **THEN** the run fails, naming the unknown marker

#### Scenario: New flow test without the marker
- **WHEN** a new test is added to a module under `tests/e2e` without a marker of its own
- **THEN** it is still selected by `-m e2e`, because the marker comes from the directory

### Requirement: Tests are organised in three tiers
The test suite SHALL keep its tests in `tests/unit`, `tests/integration` and `tests/e2e`.
- A unit test SHALL run in-process and SHALL NOT start a process.
- An integration test MAY start processes, git, the fakes and locks. It MAY run `orch run --once`, `orch run --max <n>` or a background `orch run` that it interrupts, when the behaviour it shows is one rule of a loop pass, such as a gate, a hold, a config reload, a merge mechanic, the agent environment or a stop.
- An e2e test drives `orch` against a temporary workspace and takes a ticket or a change through several stages of its lifecycle (dispatch, review, approval, merge, archive), or starts several concurrent orch processes.

The markers `unit`, `integration` and `e2e` SHALL be set from the test's directory. No test file SHALL have to move between tiers because of this rule.

#### Scenario: Selection by tier
- **WHEN** a developer runs `pytest -m unit`
- **THEN** exactly the tests under `tests/unit` run

#### Scenario: Marker from the directory
- **WHEN** a new test is added to `tests/e2e` without a marker of its own
- **THEN** `-m e2e` selects it

#### Scenario: One loop rule in integration
- **WHEN** a test shows that a dispatch pause holds new starts during one `orch run --once` pass
- **THEN** it belongs in `tests/integration` and carries the marker `integration`

#### Scenario: A lifecycle flow in e2e
- **WHEN** a test takes a ticket from dispatch through review and approval to its merge over several `orch run` passes
- **THEN** it belongs in `tests/e2e` and carries the marker `e2e`

### Requirement: Unit tests cannot start processes
A unit test that starts a process SHALL fail with a message naming the tier rule. Starting a process here means `subprocess.Popen` and the functions built on it, or `os.system`. The guard SHALL apply to every test under `tests/unit` and SHALL NOT apply to the other tiers.

#### Scenario: Subprocess in a unit test
- **WHEN** a test under `tests/unit` calls `subprocess.run(["git", "status"])`
- **THEN** the test fails, saying that unit tests may not start processes and belong in `tests/integration` instead

### Requirement: Requirement tests are marked
A test whose function name starts with `test_req<n>` SHALL carry the marker `req` with the id `REQ-<n>` without further code. A test MAY set `@pytest.mark.req("REQ-n")` itself. The suite SHALL provide a way to list the REQ ids that have at least one test.

#### Scenario: Marker from the name
- **WHEN** `tests/integration/test_req_output_matching.py` defines `test_req66_c_many_lines_is_none`
- **THEN** the test carries `req("REQ-66")` and `pytest -m req` selects it

### Requirement: The suite runs in parallel with a serial pass
The suite SHALL pass when run in parallel worker processes, `pytest -n auto -m "not serial"`, followed by a serial pass `pytest -m serial`. A test that cannot run next to others, such as concurrent orch processes, locks or a measured duration, SHALL carry the marker `serial`. A test SHALL NOT assert a wall-clock duration below 5 s. A duration that matters SHALL be measured as CPU time or as growth over input size. The parallel run SHALL be repeatable: twenty consecutive runs SHALL all pass.

#### Scenario: Parallel run
- **WHEN** a developer runs `pytest -n auto -m "not serial"` and then `pytest -m serial`
- **THEN** both pass, and together they run every test once

#### Scenario: Plain run unchanged
- **WHEN** a developer runs `pytest` without options
- **THEN** every test runs serially and passes, as before

### Requirement: Agents place new tests in the right tier
The bundled tester, worker, proposer and planner prompts SHALL say where a new test belongs, and the first three SHALL carry one identical "Where tests go" block:
- unit by default;
- integration only when the behaviour needs a real process, git or a fake;
- e2e only for loop behaviour that no lower tier can show;
- one test per behaviour, extending or parametrizing an existing test instead of a near-copy;
- requirement tests named `test_req<n>_…`.

#### Scenario: Tester prompt
- **WHEN** the bundled `tester.md` is rendered
- **THEN** it names the three test directories and the rule for choosing one

#### Scenario: Same block in every prompt
- **WHEN** `worker.md`, `tester.md` and `proposer.md` are rendered
- **THEN** each contains the "Where tests go" block exactly once, the three blocks are identical, and each says that e2e is only for loop behaviour no lower tier can show

### Requirement: The suite can select affected tests for the integration gate
With `--orch-affected`, the suite SHALL narrow only when `ORCH_GATE_SCOPE` is `attempt`, `integration` or `standalone`, reading the paths in the file named by `ORCH_GATE_CHANGED`. It SHALL select every test in any of these cases:
- the variable is missing;
- the file holds `*`;
- a path lies outside `src/beads_orch/**/*.py`, `tests/{unit,integration,e2e}/**/*.py` and the documentation paths;
- a path is a contract module, `tests/components.py`, or a source module in no component.

The documentation paths are `docs/**`, `openspec/**`, `changelog.d/**` and a `*.md` file at the repository root.

Otherwise the suite SHALL select:
- all unit tests;
- the changed test files;
- every integration or e2e module that directly imports a changed module;
- every integration or e2e module whose home component is a component of a changed `beads_orch` module, or whose home cannot be read;
- every test marked `contract` for such a component;
- every integration or e2e module listed as a reader of a changed documentation path.

It SHALL NOT select a module only because it starts `orch` or a subprocess or imports a contract module of a changed component. A documentation path SHALL select no other test. Every integration or e2e module that locates the checkout from its own file SHALL be listed in the readers table with the documentation paths it reads, which may be none.

#### Scenario: Source module changed
- **WHEN** only `src/beads_orch/platform/journal.py` changed, it is no contract module of component `telemetry`, `tests/integration/test_j.py` has home `telemetry` while `tests/integration/test_k.py` has home `gate` and imports `beads_orch.app.pool`, a contract module of `telemetry`
- **THEN** all unit tests and `test_j.py` are selected, and `test_k.py` is deselected

#### Scenario: Shared test infrastructure changed
- **WHEN** `tests/conftest.py` or a file under `tests/fakes` is among the changed paths
- **THEN** every test is selected

#### Scenario: Not under orch
- **WHEN** a developer runs `pytest --orch-affected` without `ORCH_GATE_CHANGED`
- **THEN** every test is selected

#### Scenario: Documentation only
- **WHEN** the changed paths are only `docs/adr/0099-x.md`, `openspec/changes/x/proposal.md` and `README.md`, and no module is listed as a reader of them
- **THEN** all unit tests are selected and every integration and e2e test is deselected

#### Scenario: Changelog fragment keeps its reader
- **WHEN** the changed paths are `src/beads_orch/platform/journal.py` and `changelog.d/+x.added.md`, and `tests/integration/test_extending.py` is listed as a reader of `changelog.d/`
- **THEN** the modules with the home of `beads_orch.platform.journal`, its marked contract tests and `test_extending.py` are selected, and no other integration or e2e test is

#### Scenario: Prompts and other non-Python files under src are not documentation
- **WHEN** `src/beads_orch/prompts/worker.md`, `orch.toml` or `tests/fakes/README.md` is among the changed paths
- **THEN** every test is selected

#### Scenario: A suspicious documentation path selects everything
- **WHEN** a changed path is `docs/../src/beads_orch/cli.py`, `/docs/x.md`, `docs\x.md` or `docs/` followed by U+FFFD
- **THEN** every test is selected

#### Scenario: A module that reads the checkout is listed
- **WHEN** an integration or e2e module uses `__file__` or imports `TESTS` from `tests.conftest` or `ROOT` from a test module, and it is not a key of the readers table, or a key of the table names no existing module
- **THEN** a unit test fails and names the module

#### Scenario: A contract module changed
- **WHEN** a changed path is a contract module of a component, such as `src/beads_orch/ports/vcs.py`, or `tests/components.py`
- **THEN** every test is selected

#### Scenario: Full scope is never narrowed
- **WHEN** `ORCH_GATE_SCOPE` is `full`, missing or any value other than `attempt`, `integration` and `standalone`, and the changed-paths file names one non-contract module
- **THEN** every test is selected

#### Scenario: Contract tests of the changed component
- **WHEN** only a non-contract module of component `gate` changed and a unit or integration module carries `contract("gate")` without importing any module of `gate`
- **THEN** that module is selected

#### Scenario: A test of another home that starts orch
- **WHEN** only `src/beads_orch/adapters/gatephases.py` changed, and an e2e module with home `change` starts `orch` through the `workspace` fixture without importing a module of `gate`
- **THEN** that module is deselected

#### Scenario: A home that cannot be read is kept
- **WHEN** only a non-contract module of `gate` changed, and an integration module has no `component` marker, an unknown name or does not parse
- **THEN** that module is selected

### Requirement: The e2e template workspace is built once per session
The e2e `workspace` fixture SHALL build its template workspace (git repos, fake `bd` database, `orch init`) at most once per test session per variant and give each test its own copy. A test SHALL NOT see changes another test made to its copy.

#### Scenario: Built once
- **WHEN** ten e2e tests use the same workspace variant in one session
- **THEN** the template is built once, counted by the fixture, and each test gets its own directory

#### Scenario: Isolation
- **WHEN** one e2e test creates a ticket in its workspace
- **THEN** the next test's workspace does not contain that ticket

### Requirement: A case shown in process is not repeated through processes
A value of a parser or reader that a unit test checks in process SHALL NOT be tested again by starting `orch` processes. The suite SHALL keep one process-level case per exit path or loop outcome that uses that parser or reader. A merge, parametrization, demotion or removal of tests SHALL leave every REQ id listed by `pytest --req-report` with at least one test.

#### Scenario: Pause bounds
- **WHEN** the invalid `--for` and `--until` values of `orch pause` are tested
- **THEN** every value is a case of the unit test of `state.pause_end`, and `tests/integration` has one case per error of `state.pause_end`, each exiting 1 with the state unchanged

#### Scenario: Malformed dispatch pause
- **WHEN** the malformed and expired values of the `dispatch_pause` field are tested
- **THEN** every value is a case of the unit test of `state.dispatch_pause`, and a loop pass is run only for an active, an expired and one malformed value

#### Scenario: REQ coverage kept
- **WHEN** `pytest --req-report` runs before and after tests are merged, demoted or removed
- **THEN** every REQ id with a test before still has at least one test after

### Requirement: E2e round loops defer merges only when fewer processes start
An e2e round loop SHALL merge approvals in its next `orch run --once` pass only where the measured `orch` start count per test falls. Such a loop SHALL run a closing pass if its last round leaves approvals waiting. Otherwise it SHALL keep the separate merge pass via `approve_all(merge=True)`. `Workspace.cycle` SHALL keep `approve_all(merge=True)`, because that pass also supplies dispatch work needed by later flows.

#### Scenario: Inline loop merges approvals in its next pass
- **WHEN** the inline loop in `tests/e2e/test_req_completion_supersede.py::test_req43_d_the_wait_is_logged_once_over_two_passes` runs
- **THEN** approvals are merged by the next pass, with a closing pass for any approvals left after the last round, and the wait for open descendants is logged once

#### Scenario: Inline loop keeps its separate merge pass
- **WHEN** `tests/e2e/test_req_completion_supersede.py::test_req43_b_archive_closed_with_an_open_child_leaves_the_epic_open` runs its rounds with `approve_all(merge=True)`
- **THEN** the archive closes while the epic stays open waiting for its late child, and the loop retains its separate merge pass because deferring it does not reduce process starts

#### Scenario: Workspace cycle keeps its merge pass
- **WHEN** `tests/e2e/test_openspec.py::test_change_is_planned_built_and_archived` drives planning, implementation and archiving through `Workspace.cycle`
- **THEN** each round with approvals keeps its separate merge pass, the archive closes and the change is merged into the living specs

### Requirement: Change ticket tree checks are shown at the lowest tier
The finding text, the 20-id cap and the attempt count of a plan with tickets outside its change ticket SHALL be tested in process against `kinds._spec_gap` and `specs.outside_tree`. `tests/e2e` SHALL keep one flow that sends such a plan back and passes it on the next attempt, and one flow for a record of an earlier version. Every REQ id and every `ticket-tree` scenario SHALL keep at least one test.

#### Scenario: Outside tickets in one flow
- **WHEN** the e2e flow plans a change whose planner first creates its own epic, then closes it and plans below the change ticket
- **THEN** the first attempt is sent back with a finding naming the change ticket and the outside ids, and the second attempt passes with the change ticket as the record's epic

#### Scenario: Finding and attempts in process
- **WHEN** the unit test calls `kinds._spec_gap` with 25 outside ids, first at attempt 0 and then at attempt 1 with `max_attempts` 2
- **THEN** the finding names 20 ids and `… and 5 more`, the first call sets the ticket open without `needs-human`, and the second calls `needs-human` with the outside-tree reason

#### Scenario: E2e count of the change ticket tree
- **WHEN** `tests/e2e` is collected after this change
- **THEN** it holds two of the five e2e tests that `change-ticket-tree` added, and `pytest --req-report` lists every REQ id it listed before

### Requirement: Requirement ids of tests resolve
A unit test SHALL read the register `docs/security/requirements/README.md`, the requirement files and the test sources as text, in process, and SHALL fail naming the id when a `test_req<n>` or `req("REQ-n")` id has no register line, when a `merged` line names a REQ without a file, or when a `spec` line names a capability without a spec file. It SHALL fail naming the file when another Markdown file directly in `docs/security/` holds a REQ row or register line.

#### Scenario: Test id without row or index line
- **WHEN** a test named `test_req999_x` exists and REQ-999 has no register line
- **THEN** the guard test fails and names REQ-999

#### Scenario: Moved id
- **WHEN** a requirement file is replaced by a `spec` register line for an existing capability
- **THEN** the guard test passes and the tests of that id keep their `req` marker

#### Scenario: Index line to a missing target
- **WHEN** a register line says `merged` into a REQ that has no file, or `spec` with a capability that has no spec file
- **THEN** the guard test fails and names the register line's id

#### Scenario: Row outside the requirements file
- **WHEN** `docs/security/threat-model.md` or the stub `security-requirements.md` holds a line `| **REQ-999** | … |` or `| REQ-999 | spec | … |`
- **THEN** the guard test fails and names that file

### Requirement: Helper processes are released by the test
A helper process that a test races against, such as one holding a lock, a file or a port while the test starts `orch`, SHALL hold its state until the test releases it, for example by closing the helper's stdin. It SHALL NOT release it after a fixed time. The test SHALL release the helper after the checked command has returned, also when an assertion fails, and SHALL wait for the helper's exit within the suite's process deadline.

#### Scenario: Slow start of the second orch
- **WHEN** a helper holds the instance lock and the test's `orch run --once` takes longer to reach its lock than any fixed hold time would allow
- **THEN** `orch run --once` still finds the lock held, exits 2 and names the holder's PID and host

#### Scenario: Holder of an empty lock file
- **WHEN** a helper holds the lock without writing its details and the test starts `orch run --once`
- **THEN** the lock is held for the whole run, and orch exits 2 and names the holder as unknown

#### Scenario: Assertion fails while the helper holds
- **WHEN** an assertion of the test fails while the helper still holds the lock
- **THEN** the test closes the helper's stdin, and the helper releases the lock and exits within the process deadline

### Requirement: The fake agent keeps its sessions in the suite's basetemp
The fake agent SHALL keep its session store in the directory named by `ORCH_TEST_FAKE_SESSIONS` when it is set. For each test session the suite SHALL set it to an existing directory below its pytest basetemp and SHALL restore the earlier value afterwards, so no fake session lands in the system temp directory. (REQ-254)

#### Scenario: Store follows the variable
- **WHEN** the fake agent runs with `ORCH_TEST_FAKE_SESSIONS` set to a directory and `TMPDIR` set to another one
- **THEN** the session file is in the variable's directory and nothing is in `TMPDIR`

#### Scenario: Suite sets the store
- **WHEN** a test of the suite runs
- **THEN** `ORCH_TEST_FAKE_SESSIONS` names an existing directory below the session's basetemp

### Requirement: Gate command field restores are shown in process
The restore of the run's ticket's `test` field SHALL be tested in process against `agents.restore_ticket`: setting it back, unsetting it, a failing write, and log lines without field values. `tests/e2e` SHALL keep one flow in which an agent changes the run's ticket's gate command and the attempt gate runs the restored one. Every scenario of "orch restores the run's ticket after an agent run" SHALL keep a test.

#### Scenario: Rewritten gate command in one flow
- **WHEN** the e2e flow runs a ticket whose `test` field passes the gate and whose agent sets the field to a command that fails it
- **THEN** after the run the field holds its old value, the attempt gate passes, the output names `test field changed` and neither value appears in the output or the ticket history

#### Scenario: Restore cases in process
- **WHEN** the unit test calls `agents.restore_ticket` for a field that was set and changed, set and removed, absent and added, and set with a failing write
- **THEN** it records `set_metadata` with the old value, `set_metadata` with the old value, `unset_metadata`, and the log line `t1: restoring test field failed: 1`, and no log line or returned line holds the old value

### Requirement: Gate command field writes keep one e2e flow
The proposal ticket's field and its hold without metadata SHALL be tested in process against `pipeline._propose`. The existing e2e proposal flow SHALL show the field on the proposal ticket. Every REQ id and every `gate-command-field` scenario SHALL keep at least one test.

#### Scenario: Proposal ticket without metadata in process
- **WHEN** the unit test runs `pipeline._propose` without metadata support
- **THEN** the proposal ticket is held with `needs-human` and its description holds no gate line

#### Scenario: E2e count of the gate command field
- **WHEN** `tests/e2e` is collected after this change
- **THEN** it holds one of the seven e2e tests that `gate-command-field` added, and `pytest --req-report` lists every REQ id it listed before

### Requirement: Contract tests are marked
REQ-747: A test of either side of a component's contract SHALL carry the marker `contract(<name>)`, registered in `pyproject.toml`, with `<name>` a component of `tests/components.py`. The port contract tests `tests/integration/test_contract_gate.py`, `test_contract_tracker.py` and `test_contract_vcs.py` SHALL carry it. A unit test SHALL fail for an unknown name and name the test module.

#### Scenario: Port contract tests are marked
- **WHEN** the suite is collected
- **THEN** every test of `tests/integration/test_contract_gate.py` carries `contract("gate")`, and the tracker and vcs contract tests carry the name of their port's component

#### Scenario: Unknown component name
- **WHEN** a test module sets `pytestmark = pytest.mark.contract("nowhere")`
- **THEN** the marker check fails and names the module and `nowhere`

### Requirement: Every integration and e2e test module has one home component
REQ-760: Every `test_*.py` module under `tests/integration` and `tests/e2e` SHALL carry exactly one module-level marker `component(<name>)`, registered in `pyproject.toml`, with `<name>` a key of `COMPONENTS` in `tests/components.py`: the component whose behaviour it tests. A unit test SHALL read the markers with `ast` and fail for a module with none, two, a non-literal or an unknown name, naming the module.

#### Scenario: A module without a home
- **WHEN** `tests/integration/test_x.py` sets no `component` marker
- **THEN** the home check fails and names `tests/integration/test_x.py`

#### Scenario: An unknown home
- **WHEN** a test module sets `pytestmark = [pytest.mark.component("nowhere")]`
- **THEN** the home check fails and names the module and `nowhere`

#### Scenario: Two homes
- **WHEN** a test module carries `component("git")` and `component("gate")`
- **THEN** the home check fails and names the module and both names

#### Scenario: The suite has a home everywhere
- **WHEN** the check runs on the tree after the homing task
- **THEN** it passes, and helper modules, `conftest.py` and `tests/unit` need no marker

### Requirement: Integration and e2e tests use other components only through contract modules
REQ-761: An integration or e2e test module SHALL import a module of a component other than its home only when that module is a contract module. Imports inside functions and under `TYPE_CHECKING` SHALL count. A unit test SHALL resolve imports with `ast` only, without importing the module, and name the test module, the imported module and both components.

#### Scenario: A test reaches into another component
- **WHEN** a module with `component("dispatch")` imports `beads_orch.services.merge`, a non-contract module of `git`, inside a test function
- **THEN** the test import check fails and names the module, `beads_orch.services.merge`, `dispatch` and `git`

#### Scenario: Contract and home imports pass
- **WHEN** a module with `component("dispatch")` imports `beads_orch.app.loop.run`, `beads_orch.app.merge` (a contract module of `git`) and `beads_orch.ports.vcs`
- **THEN** the test import check passes for it

#### Scenario: The suite follows the rule
- **WHEN** the check runs on the tree at the change merge
- **THEN** it passes with no exception table

### Requirement: The selection of a non-contract change stays small
REQ-762: For each component with a non-contract module, a unit test SHALL run `select_affected` on the real tree for a change of only its largest non-contract module other than an `__init__.py` by line count (ties by name; a change to an `__init__.py` selects everything by design) and fail when it keeps more than 25 % of the `test_*.py` modules under `tests/integration` and `tests/e2e`, naming the component, the module and the count.

#### Scenario: Within the bound
- **WHEN** the largest non-contract module of `gate` changes and 30 of 342 test modules have home `gate` or import it
- **THEN** the bound test passes for `gate`

#### Scenario: Above the bound
- **WHEN** a component's largest non-contract module keeps 90 of 342 test modules
- **THEN** the bound test fails and names the component, the module and 90

#### Scenario: A package `__init__.py` is not the sample
- **WHEN** the largest non-contract file of a component is the `__init__.py` of a package
- **THEN** the bound test measures the largest non-contract module other than `__init__.py`

#### Scenario: A component of contract modules only
- **WHEN** every module of a component is a contract module
- **THEN** the bound test skips that component with the reason "contract only"
