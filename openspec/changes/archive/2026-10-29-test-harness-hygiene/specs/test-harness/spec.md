## MODIFIED Requirements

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

## ADDED Requirements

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
