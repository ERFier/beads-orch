## MODIFIED Requirements

### Requirement: The suite can select affected tests for the integration gate
With `--orch-affected`, the suite SHALL read the paths in the file named by `ORCH_GATE_CHANGED`. It SHALL select every test in any of these cases:
- the variable is missing;
- the file holds `*`;
- a path lies outside `src/beads_orch/**/*.py`, `tests/{unit,integration,e2e}/**/*.py` and the documentation paths.

The documentation paths are `docs/**`, `openspec/**`, `changelog.d/**` and a `*.md` file at the repository root.

Otherwise the suite SHALL select:
- all unit tests;
- the changed test files;
- every integration or e2e module that directly imports a changed `beads_orch` module;
- every integration or e2e module listed as a reader of a changed documentation path.

A documentation path SHALL select no other test. Every integration or e2e module that locates the checkout from its own file SHALL be listed in the readers table with the documentation paths it reads, which may be none.

#### Scenario: Source module changed
- **WHEN** only `src/beads_orch/journal.py` changed, and `tests/integration/test_j.py` imports `beads_orch.journal` while `tests/integration/test_k.py` does not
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
- **WHEN** the changed paths are `src/beads_orch/journal.py` and `changelog.d/+x.added.md`, and `tests/integration/test_extending.py` is listed as a reader of `changelog.d/`
- **THEN** the importers of `beads_orch.journal` and `test_extending.py` are selected, and no other integration or e2e test is

#### Scenario: Prompts and other non-Python files under src are not documentation
- **WHEN** `src/beads_orch/prompts/worker.md`, `orch.toml` or `tests/fakes/README.md` is among the changed paths
- **THEN** every test is selected

#### Scenario: A suspicious documentation path selects everything
- **WHEN** a changed path is `docs/../src/beads_orch/cli.py`, `/docs/x.md`, `docs\x.md` or `docs/` followed by U+FFFD
- **THEN** every test is selected

#### Scenario: A module that reads the checkout is listed
- **WHEN** an integration or e2e module uses `__file__` or imports `TESTS` from `tests.conftest` or `ROOT` from a test module, and it is not a key of the readers table, or a key of the table names no existing module
- **THEN** a unit test fails and names the module
