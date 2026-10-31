# dispatcher-lifecycle Specification

## Purpose
Defines how the dispatcher starts, stops and recovers: one running loop per workspace, graceful shutdown, recovery of tickets left behind by a dead run, consistent state across concurrent orch commands, and taking up configuration changes.

## Requirements

### Requirement: One running loop per workspace
`orch run` SHALL hold an instance lock in the workspace's data directory for as long as it runs. A second `orch run` for the same workspace SHALL refuse to start, naming the process that holds the lock. A lock whose process no longer exists SHALL be taken over with a warning.

#### Scenario: Second loop
- **WHEN** `orch run` is started while another `orch run` of the same workspace is running
- **THEN** the second exits non-zero and names the running process

#### Scenario: Stale lock
- **WHEN** the lock names a process that no longer exists
- **THEN** `orch run` logs a warning, takes over the lock and starts

### Requirement: Graceful shutdown
On the first interrupt (Ctrl+C or SIGINT), `orch run` SHALL let every running job finish, start no further job, and exit, logging that it will stop and naming the running tickets. On a second interrupt it SHALL stop every running agent and gate, set each running job's ticket back to `open` without counting an attempt, save its state and exit. Agent and gate processes SHALL NOT receive the console's interrupt themselves. The interrupt handler SHALL NOT wait for a lock that the interrupted thread may hold. It SHALL take no lock that is not re-entrant, so an interrupt that arrives while the main thread holds the lock of an event the loop uses still takes effect.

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

#### Scenario: Interrupt while the loop's event lock is held
- **WHEN** the first interrupt arrives while ticket job A runs and the main thread holds the lock of the loop's wake event
- **THEN** the handler returns without waiting for that lock and logs `stopping after A`
- **AND** orch lets A finish, dispatches no further ticket and exits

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

### Requirement: Concurrent commands do not lose state changes
State changes made by `orch run`, `orch approve`, `orch pause`, `orch unpause`, `orch answer`, `orch plan` and `orch ask` SHALL be written so that a change by one command is never overwritten by another command that loaded the state earlier. Writes SHALL be atomic: a crash during a write leaves either the old or the new file.

#### Scenario: Approve during a run
- **WHEN** `orch approve` records the approval of ticket A while `orch run` is processing ticket B, and both save afterwards
- **THEN** the state file contains A's approval and B's processing result

#### Scenario: Archive ticket recorded once
- **WHEN** `orch run` records an archive ticket for a change while another command saves state
- **THEN** the record survives, and the next pass does not create a second archive ticket

#### Scenario: Pause during a run
- **WHEN** `orch pause --all` saves the dispatch hold while `orch run` saves a merge result
- **THEN** the state file contains both, and the next pass starts no ticket

### Requirement: Configuration changes take effect while running
At the start of each loop pass, `orch run` SHALL reload `orch.toml` if the file changed since it was loaded, and log "config reloaded". If the changed file is invalid, orch SHALL keep the previous configuration and log the error. After a reload, tickets labeled `ready-to-merge` whose repo no longer requires approval SHALL be merged in that pass.

#### Scenario: Approval turned off
- **WHEN** `require_approval` is set to `false` while `orch run` is running and ticket T waits `ready-to-merge`
- **THEN** within the next loop pass orch logs "config reloaded" and merges T

#### Scenario: Broken edit
- **WHEN** `orch.toml` is saved with a syntax error while `orch run` is running
- **THEN** orch logs the error, keeps working with the previous configuration, and does not exit
