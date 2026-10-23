## ADDED Requirements

### Requirement: A shared merge-gate failure holds the ticket behind its fix
When the merge gate of a change member into its integration branch fails, orch SHALL check the files of the failing tests the gate names. If the ticket's diff touches none of them and another open ticket of the change, not an ancestor or descendant, names each of them in its `TEST:` line or `Files:` line, orch SHALL add a dependency on that ticket, keep `ready-to-merge` and count no send-back. Otherwise it SHALL route the failure as before.

#### Scenario: Stale e2e tests with an open fix ticket
- **WHEN** the merge gate of `x.24` fails in `tests/e2e/test_pause.py`, `x.24` does not touch that file, and the open `x.22.1` of change `x` has `TEST: pytest tests/e2e/test_pause.py`
- **THEN** `x.24` depends on `x.22.1`, keeps `ready-to-merge`, its send-back count is unchanged and no agent run starts for it

#### Scenario: Ticket touches the failing test file
- **WHEN** the failing tests lie in a file that the ticket's own diff changes
- **THEN** the ticket is sent back as before

#### Scenario: No ticket targets the failing tests
- **WHEN** no other open ticket of the change names the failing test files
- **THEN** the ticket is sent back as before

#### Scenario: Gate names no failing tests
- **WHEN** the failed merge gate output names no failing test
- **THEN** the ticket is sent back as before

### Requirement: A ready-to-merge ticket with an open blocker waits
The merge pass SHALL NOT merge a ready-to-merge ticket that has an open blocking dependency, SHALL log the wait once per change of the blocking set, and SHALL merge it with a fresh merge gate in a later pass once no blocker is open.

#### Scenario: Fix ticket merges
- **WHEN** `x.24` is held behind `x.22.1` and `x.22.1` is merged and closed
- **THEN** the next pass runs the merge gate for `x.24` again and merges it into `feature/x` when it passes

#### Scenario: Blocker still open
- **WHEN** a ready-to-merge ticket depends on an open ticket over several passes
- **THEN** no merge gate runs for it and the wait is logged once
