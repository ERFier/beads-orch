## MODIFIED Requirements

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
