## ADDED Requirements

### Requirement: Contract tests are marked
REQ-747: A test of either side of a component's contract SHALL carry the marker `contract(<name>)`, registered in `pyproject.toml`, with `<name>` a component of `tests/components.py`. The port contract tests `tests/integration/test_contract_gate.py`, `test_contract_tracker.py` and `test_contract_vcs.py` SHALL carry it. A unit test SHALL fail for an unknown name and name the test module.

#### Scenario: Port contract tests are marked
- **WHEN** the suite is collected
- **THEN** every test of `tests/integration/test_contract_gate.py` carries `contract("gate")`, and the tracker and vcs contract tests carry the name of their port's component

#### Scenario: Unknown component name
- **WHEN** a test module sets `pytestmark = pytest.mark.contract("nowhere")`
- **THEN** the marker check fails and names the module and `nowhere`

## MODIFIED Requirements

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
- every integration or e2e module that directly imports any module of a component of a changed `beads_orch` module;
- every test marked `contract` for such a component;
- every integration or e2e module listed as a reader of a changed documentation path.

A documentation path SHALL select no other test. Every integration or e2e module that locates the checkout from its own file SHALL be listed in the readers table with the documentation paths it reads, which may be none.

#### Scenario: Source module changed
- **WHEN** only `src/beads_orch/platform/journal.py` changed, it is no contract module, `tests/integration/test_j.py` imports a module of its component while `tests/integration/test_k.py` imports none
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
- **THEN** the importers of the component of `beads_orch.platform.journal`, its marked contract tests and `test_extending.py` are selected, and no other integration or e2e test is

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
