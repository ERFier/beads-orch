## ADDED Requirements

### Requirement: The suite can select affected tests for the integration gate
With `--orch-affected`, the suite SHALL read the paths in the file named by `ORCH_GATE_CHANGED`. It SHALL select every test when the variable is missing, when the file holds `*`, or when a path lies outside `src/beads_orch/**/*.py` and `tests/{unit,integration,e2e}/**/*.py`. Otherwise it SHALL select all unit tests, the changed test files, and every integration or e2e module that directly imports a changed `beads_orch` module.

#### Scenario: Source module changed
- **WHEN** only `src/beads_orch/journal.py` changed, and `tests/integration/test_j.py` imports `beads_orch.journal` while `tests/integration/test_k.py` does not
- **THEN** all unit tests and `test_j.py` are selected, and `test_k.py` is deselected

#### Scenario: Shared test infrastructure changed
- **WHEN** `tests/conftest.py` or a file under `tests/fakes` is among the changed paths
- **THEN** every test is selected

#### Scenario: Not under orch
- **WHEN** a developer runs `pytest --orch-affected` without `ORCH_GATE_CHANGED`
- **THEN** every test is selected

### Requirement: The e2e template workspace is built once per session
The e2e `workspace` fixture SHALL build its template workspace (git repos, fake `bd` database, `orch init`) at most once per test session per variant and give each test its own copy. A test SHALL NOT see changes another test made to its copy.

#### Scenario: Built once
- **WHEN** ten e2e tests use the same workspace variant in one session
- **THEN** the template is built once, counted by the fixture, and each test gets its own directory

#### Scenario: Isolation
- **WHEN** one e2e test creates a ticket in its workspace
- **THEN** the next test's workspace does not contain that ticket
