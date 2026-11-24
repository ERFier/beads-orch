## ADDED Requirements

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
