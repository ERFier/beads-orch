## ADDED Requirements

### Requirement: A waiting release gate goes first
REQ-673: Among the waiting agent runs and gates, orch SHALL serve a waiting release gate before every other waiting start, whatever the order they began to wait, and SHALL start the first start of this order whose checks pass. Release gates SHALL keep the order they began to wait among themselves, and every other start SHALL keep its order behind them. `<data>/pool.json` SHALL list the waiting starts in this order.

#### Scenario: Release passes ahead of an earlier merge gate
- **WHEN** a merge gate of ticket `app-7` began to wait before the release gate of `app`, and both pass their checks
- **THEN** the release gate starts, and the merge gate waits with `waiting for earlier start`

#### Scenario: Two release gates
- **WHEN** the release gates of repos `a` and `b` wait, `a` began to wait first, and both pass their checks
- **THEN** the release gate of `a` starts first

#### Scenario: No release waits
- **WHEN** no release gate waits and two merge gates wait
- **THEN** they are served in the order they began to wait, as before

### Requirement: Other gates wait while a release gate waits for gate room
REQ-674: While a release gate waits with `max_gates <n> reached` or the gate CPU share reason, orch SHALL admit no other gate start, attempt, rerun, merge and pipeline command alike; each SHALL wait with `waiting for release gate`. Running gates and agent runs SHALL NOT be stopped, and agent runs SHALL still be admitted. When the release gate waits for any other reason, other gates SHALL be admitted as before.

#### Scenario: Gate share full
- **WHEN** the gate share is 60 % of 6 cores, running gates need 4.0 cores, the release gate needs 4.4 cores, and an attempt gate needing 1.0 core waits
- **THEN** the attempt gate waits with `waiting for release gate`, and the release gate starts once the running gates have finished

#### Scenario: Agents are not held
- **WHEN** a release gate waits with `max_gates 2 reached` and a review run waits whose checks pass
- **THEN** the review run starts

#### Scenario: Release waits for memory
- **WHEN** a release gate waits for memory and a merge gate whose checks pass waits
- **THEN** the merge gate starts, as before

#### Scenario: Running gates finish
- **WHEN** `max_gates = 2`, no CPU or memory limit is set, a release gate waits with `max_gates 2 reached` and two merge gates run
- **THEN** both merge gates run to their end, and the release gate starts after the first of them ends

## MODIFIED Requirements

### Requirement: Resource admission is decided by the manager
REQ-644: Whether a waiting agent run or gate may start now SHALL be decided by the manager from the start's need, the running starts, the waiting release gates, the active limits and the machine readings, with the checks and texts `max_gates`, tool `max_parallel`, no estimate, memory reserve, swap growth, gate CPU share, CPU target, and the release order and hold (REQ-673, REQ-674). `pool.Admission` SHALL keep the waiting, the parking and the queue file and SHALL ask the manager.

#### Scenario: Second gate waits
- **WHEN** `max_gates = 1`, one merge gate runs, and an attempt gate is due
- **THEN** the manager returns `max_gates 1 reached` for the attempt gate, and its job parks as before

#### Scenario: Gate share
- **WHEN** the gate CPU share is 50 % of 8 cores, running gates need 3 cores, and a gate needing 2 cores waits
- **THEN** the manager returns `cpu: gates 3.0 of 4.0 cores, need 2.0, gate share 50 %`

#### Scenario: Nothing runs
- **WHEN** no start runs and a start without an estimate waits
- **THEN** the manager admits it
