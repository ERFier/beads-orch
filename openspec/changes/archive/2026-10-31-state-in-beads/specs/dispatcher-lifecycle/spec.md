## MODIFIED Requirements

### Requirement: Recovery of an interrupted ticket
orch SHALL record in its state every job it runs, with its ticket, and clear the record when the job ends. When `orch run` starts and finds records left by a process that no longer runs, including a single `running` marker of an older orch, or `in_progress` tickets claimed by its own instance id, it SHALL set each such ticket back to `open` without counting an attempt, unless the ticket is closed or carries a hold label. It SHALL log "recovered interrupted run" for each.

#### Scenario: Killed process
- **WHEN** orch was killed while processing ticket T, and `orch run` is started again
- **THEN** T is `open`, its attempt count is unchanged, and the log names T as recovered

#### Scenario: Killed with two jobs
- **WHEN** orch was killed while jobs for tickets A and B ran, and `orch run` is started again
- **THEN** A and B are `open` with unchanged attempt counts, and the log names both as recovered

#### Scenario: Marker of an older orch
- **WHEN** `state.json` holds a `running` marker for ticket T written by an older orch, and `orch run` starts
- **THEN** T is `open` and the log names T as recovered

#### Scenario: Other in-progress tickets are only reported
- **WHEN** a ticket with a role label is `in_progress` without a hold label, is not a recorded ticket and is not claimed by this instance
- **THEN** `orch run` and `orch status` list it as possibly orphaned and do not change it

#### Scenario: Claim without a record
- **WHEN** ticket T is `in_progress` with this instance's id as assignee, `state.json` has no `runs` entry for it, and `orch run` starts
- **THEN** T is `open` without an assignee, its attempt count is unchanged, and the log has `recovered interrupted run: T (claim)`

#### Scenario: Claim of another orch instance
- **WHEN** ticket T is `in_progress` with assignee `orch-0123456789ab`, which is not this instance's id
- **THEN** `orch run` lists T as claimed by another orch instance and does not change it
