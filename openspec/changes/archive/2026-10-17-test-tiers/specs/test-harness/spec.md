## ADDED Requirements

### Requirement: Tests are organised in three tiers
The test suite SHALL keep its tests in `tests/unit`, `tests/integration` and `tests/e2e`.
- A unit test SHALL run in-process and SHALL NOT start a process.
- An integration test MAY start processes, git, the fakes and locks, but SHALL NOT drive `orch run` loop passes.
- An e2e test drives `orch` against a temporary workspace through loop passes, or starts several concurrent orch processes.

The markers `unit`, `integration` and `e2e` SHALL be set from the test's directory.

#### Scenario: Selection by tier
- **WHEN** a developer runs `pytest -m unit`
- **THEN** exactly the tests under `tests/unit` run

#### Scenario: Marker from the directory
- **WHEN** a new test is added to `tests/e2e` without a marker of its own
- **THEN** `-m e2e` selects it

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
The bundled tester, worker and planner prompts SHALL say where a new test belongs:
- unit by default;
- integration when it needs processes, git or fakes;
- e2e only for behaviour of the loop;
- requirement tests named `test_req<n>_…`.

#### Scenario: Tester prompt
- **WHEN** the bundled `tester.md` is rendered
- **THEN** it names the three test directories and the rule for choosing one

## MODIFIED Requirements

### Requirement: End-to-end tests carry the e2e marker
The test suite SHALL register a pytest marker `e2e` in `pyproject.toml`. The marker SHALL be set on every test in `tests/e2e`, the tests that start `orch` (or `python -m beads_orch`) as a subprocess against a temporary workspace and drive it through loop passes, or start several concurrent orch processes. It SHALL be set from the directory, not per module. `pytest -m "not e2e"` SHALL run every other test, and `pytest` without `-m` SHALL keep running all tests. An unregistered marker SHALL fail the run (`--strict-markers`).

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
