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
The test suite SHALL register a pytest marker `e2e` in `pyproject.toml`. The marker SHALL be set on every test that starts `orch` (or `python -m beads_orch`) as a subprocess against a temporary workspace and drives it through loop passes, and on tests that start several concurrent orch processes. `pytest -m "not e2e"` SHALL run every other test, and `pytest` without `-m` SHALL keep running all tests. An unregistered marker SHALL fail the run (`--strict-markers`).

#### Scenario: Fast selection
- **WHEN** a developer runs `pytest -m "not e2e"`
- **THEN** no test in `tests/test_flow.py` runs, and the unit tests of the gate, the config and the prompts do

#### Scenario: Full suite unchanged
- **WHEN** a developer runs `pytest`
- **THEN** the same tests run as before the marker was added

#### Scenario: Misspelt marker
- **WHEN** a test is marked `@pytest.mark.e2e2`
- **THEN** the run fails, naming the unknown marker

#### Scenario: New flow test without the marker
- **WHEN** a new test in `tests/test_flow.py` is added without a marker of its own
- **THEN** it is still selected by `-m e2e`, because the marker is set for the whole module
