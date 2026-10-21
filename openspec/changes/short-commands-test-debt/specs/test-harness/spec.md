## ADDED Requirements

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

### Requirement: The workspace cycle merges approvals in its next pass
The e2e helper `Workspace.cycle` SHALL NOT start a separate `orch run --once` after its `orch approve` when its next round starts with `orch run --once`. It SHALL run one more pass only when it ends with approvals that no pass has merged yet.

#### Scenario: Cycle with approvals
- **WHEN** `Workspace.cycle` approves units in a round and continues with another round
- **THEN** the next round's `orch run --once` merges them, and no extra `orch run --once` process is started for that round

#### Scenario: Last round approves
- **WHEN** `Workspace.cycle` approves units in its last round
- **THEN** it runs one more `orch run --once`, and the approved units are merged when it returns
