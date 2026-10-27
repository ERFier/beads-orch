## MODIFIED Requirements

### Requirement: Graceful shutdown
On the first interrupt (Ctrl+C or SIGINT), `orch run` SHALL let every running job finish, start no further job, and exit, logging that it will stop and naming the running tickets. On a second interrupt it SHALL stop every running agent and gate, set each running job's ticket back to `open` without counting an attempt, save its state and exit. Agent and gate processes SHALL NOT receive the console's interrupt themselves.

#### Scenario: One Ctrl+C
- **WHEN** the user presses Ctrl+C once while an agent works on a ticket
- **THEN** the agent run completes and its result is processed as usual
- **AND** orch exits without dispatching another ticket

#### Scenario: Two Ctrl+C
- **WHEN** the user presses Ctrl+C twice while an agent works on a ticket
- **THEN** the agent process is stopped, the ticket is `open` with an unchanged attempt count, and orch exits

#### Scenario: Two Ctrl+C with two jobs
- **WHEN** the user presses Ctrl+C twice while ticket jobs A and B run agents
- **THEN** both agent processes are stopped, A and B are `open` with unchanged attempt counts, and orch exits

### Requirement: Recovery of an interrupted ticket
orch SHALL record in its state every job it runs, with its ticket, and clear the record when the job ends. When `orch run` starts and finds records left by a process that no longer runs, including a single `running` marker of an older orch, it SHALL set each recorded ticket back to `open` without counting an attempt, unless the ticket is closed or carries a hold label. It SHALL log "recovered interrupted run" for each.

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
- **WHEN** a ticket with a role label is `in_progress` without a hold label and is not a recorded ticket
- **THEN** `orch run` and `orch status` list it as possibly orphaned and do not change it
