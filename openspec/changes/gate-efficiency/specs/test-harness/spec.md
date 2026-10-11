## ADDED Requirements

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
