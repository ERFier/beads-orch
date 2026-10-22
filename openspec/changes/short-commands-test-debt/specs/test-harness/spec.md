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

### Requirement: E2e round loops defer merges only when fewer processes start
An e2e round loop SHALL merge approvals in its next `orch run --once` pass only where the measured `orch` start count per test falls. Such a loop SHALL run a closing pass if its last round leaves approvals waiting. Otherwise it SHALL keep the separate merge pass via `approve_all(merge=True)`. `Workspace.cycle` SHALL keep `approve_all(merge=True)`, because that pass also supplies dispatch work needed by later flows.

#### Scenario: Inline loop merges approvals in its next pass
- **WHEN** the inline loops in `tests/e2e/test_openspec.py::test_wait_is_logged_once_per_descendant_set` and `tests/e2e/test_req_completion_supersede.py::test_req43_d_the_wait_is_logged_once_over_two_passes` run
- **THEN** approvals are merged by the next pass, with a closing pass for any approvals left after the last round, and the wait for open descendants is logged once

#### Scenario: Inline loop keeps its separate merge pass
- **WHEN** `tests/e2e/test_req_completion_supersede.py::test_req43_b_archive_closed_with_an_open_child_leaves_the_epic_open` runs its rounds with `approve_all(merge=True)`
- **THEN** the archive closes while the epic stays open waiting for its late child, and the loop retains its separate merge pass because deferring it does not reduce process starts

#### Scenario: Workspace cycle keeps its merge pass
- **WHEN** `tests/e2e/test_openspec.py::test_change_is_planned_built_and_archived` drives planning, implementation and archiving through `Workspace.cycle`
- **THEN** each round with approvals keeps its separate merge pass, the archive closes and the change is merged into the living specs
