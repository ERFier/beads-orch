## MODIFIED Requirements

### Requirement: Work runs as jobs in a worker pool
`orch run` SHALL run ticket processing, the merges into one target branch, a repo's pipeline step and the approval summary as jobs, at most the active profile's `max_parallel` at once (default 1); a parked job SHALL NOT count. In each pass it SHALL offer jobs in the order merges, summary, pipeline steps, tickets in dispatch order. Holds and `wip_limit` SHALL apply at each start. With `max_parallel = 1` it SHALL run one job at a time in the order of the serial loop.

#### Scenario: Default stays serial
- **WHEN** no settings file exists and tickets A and B of different changes are ready
- **THEN** orch runs A to the end before it starts B, as before this change

#### Scenario: Two tickets at once
- **WHEN** the profile sets `max_parallel = 2` and tickets A and B of different changes are ready
- **THEN** orch starts B while A's agent still runs, each in its own worktree

#### Scenario: Limit lowered while jobs run
- **WHEN** two jobs run and the profile switches to `max_parallel = 1`
- **THEN** both jobs finish and no new job starts until at most one job runs

### Requirement: Gates and tools have their own limits
At most the active profile's `max_gates` gates (default 1) SHALL run at once, of every gate kind. At most `[tools.<name>] max_parallel` agent runs of that tool SHALL run at once (default no limit). A gate or agent run over a limit SHALL wait inside its job, which parks while it waits. `orch run` SHALL reject a `max_parallel` or `max_gates` below 1 and a tool `max_parallel` that is not an integer ≥ 1, naming the key.

#### Scenario: Second gate waits
- **WHEN** `max_parallel = 2`, `max_gates = 1`, and ticket A's merge gate runs when ticket B's attempt gate is due
- **THEN** B's gate starts only after A's gate ended, and B's job is parked while it waits, so another job may start in its slot

#### Scenario: Tool limit
- **WHEN** `[tools.claude-opus] max_parallel = 1` and two ticket jobs both select `claude-opus`
- **THEN** the second agent run starts only after the first ended

#### Scenario: Invalid tool limit
- **WHEN** `orch.toml` sets `[tools.claude-opus] max_parallel = 0`
- **THEN** `orch run` exits 2 with a message naming `tools.claude-opus.max_parallel`

### Requirement: Admission control keeps the machine inside its limits
When another agent or gate of orch runs, an agent run or gate SHALL start only if: with `memory_reserve_mb`, `MemAvailable` minus the unused estimates of running starts and its own stays at or above the reserve and swap did not grow; with `cpu_target`, busy cores plus its estimate stay within that share of the cores; for a gate, the gate share holds; and, when a check applies, it has an estimate. When nothing else runs, it SHALL start. A check whose reading is unavailable SHALL be skipped.

#### Scenario: Memory would not fit
- **WHEN** `memory_reserve_mb = 512`, an agent runs, 1800 MB are available and the next merge gate's estimate is 1500 MB
- **THEN** the merge gate waits, and starts once the estimate fits

#### Scenario: Nothing else runs
- **WHEN** no agent or gate of orch runs and the next gate's estimate exceeds the free memory
- **THEN** the gate starts

#### Scenario: Unknown need waits
- **WHEN** an agent run of orch is running and the next gate has no estimate
- **THEN** the gate starts only when no other agent or gate of orch runs

#### Scenario: Platform without readings
- **WHEN** `memory_reserve_mb` is set and `/proc/meminfo` does not exist
- **THEN** the memory check is skipped and only the count limits apply

### Requirement: Gates have their own CPU share
A profile MAY set `gate_cpu_target`, a percentage. When it is set, admission SHALL admit a gate only if the estimates of the running gates plus its own stay within `gate_cpu_target` percent of the cores; agent estimates and the load average SHALL NOT count against this share. The `cpu_target` check SHALL still apply to every start. A gate refused by its share SHALL give the reason `cpu: gates <x> of <y> cores, need <x>, gate share <n> %`.

#### Scenario: Gate waits, agent starts
- **WHEN** `cpu_target = 90` and `gate_cpu_target = 60` on 6 cores, a merge gate with an estimate of 3.0 cores runs, the load average is 3.5, the next attempt gate needs 1.0 core and an agent run needs 0.4
- **THEN** the attempt gate waits with `cpu: gates 3.0 of 3.6 cores, need 1.0, gate share 60 %`, and the agent run starts

#### Scenario: Agents and outside load do not count
- **WHEN** `cpu_target = 90` and `gate_cpu_target = 70` on 6 cores, a merge gate with an estimate of 2.1 cores and two agent runs of 0.3 each run, the load average is 2.2 and the next attempt gate needs 2.0 cores
- **THEN** the attempt gate starts

#### Scenario: Machine target still applies
- **WHEN** `cpu_target = 90` and `gate_cpu_target = 60` on 6 cores, no gate but one agent run of 0.3 cores runs, the load average is 4.8 and the next attempt gate needs 1.0 core
- **THEN** the attempt gate waits with `cpu: busy 4.8 of 6 cores, need 1.0, target 90 %`

#### Scenario: Without the key nothing changes
- **WHEN** `cpu_target = 90` and no `gate_cpu_target` on 6 cores, a merge gate runs, the load average is 3.5 and the next attempt gate needs 1.0 core
- **THEN** the attempt gate starts, as before this change

#### Scenario: Only gates limited
- **WHEN** `gate_cpu_target = 60` and no `cpu_target` and no `memory_reserve_mb`, a gate runs, and the next agent run has no estimate
- **THEN** the agent run starts without waiting for an estimate

#### Scenario: A gate alone still runs
- **WHEN** `gate_cpu_target = 10` and nothing else of orch runs
- **THEN** the next gate starts whatever its estimate

## ADDED Requirements

### Requirement: A start waiting in admission parks its job
With `max_parallel` of 2 or more, a job whose agent run or gate cannot start at its first admission check SHALL be parked while it waits: it SHALL NOT count against `max_parallel`, and orch MAY start another job in its slot. At most `max_parallel` jobs SHALL be parked at once; a further waiting start SHALL keep its slot. A parked job SHALL keep its keys, its `runs` entry and its `<data>/pool.json` line (REQ-508).

#### Scenario: Agent starts while a gate waits
- **WHEN** `max_parallel = 2`, ticket A's merge gate runs, ticket B's attempt gate waits with a `cpu:` reason, and ticket C is ready
- **THEN** orch starts C's job while B's gate waits, C's agent run starts, and the log has one line `B: attempt gate waits: cpu: …`

#### Scenario: Parked ticket not started twice
- **WHEN** B's job is parked and a stale `bd ready` row still lists B
- **THEN** orch does not start a second job for B

#### Scenario: Serial loop does not park
- **WHEN** `max_parallel = 1`
- **THEN** no job is parked, as before this change

#### Scenario: Park limit reached
- **WHEN** `max_parallel = 2`, the jobs of A and B are parked, and C's agent run then must wait
- **THEN** C's job keeps its slot

### Requirement: A parked start goes before new jobs
When a parked job's start is admitted and no slot is free, it SHALL wait with the reason `waiting for a job slot`, and orch SHALL start no new job that takes a slot until it resumed. The next free slot SHALL go to it; parked starts SHALL resume in the order they began to wait. A start that waits only behind it SHALL park even at the park limit (REQ-509).

#### Scenario: Gate not starved by agent runs
- **WHEN** `max_parallel = 2`, B's attempt gate is parked, C's and D's agent runs fill both slots, ticket E is ready, and B's gate is admitted
- **THEN** B's gate waits with `waiting for a job slot`, E is not started, and B's gate starts when C's job ends, before E

#### Scenario: Parked starts resume in order
- **WHEN** B's gate parked before F's gate, both are admitted and one slot frees
- **THEN** B's gate starts first

#### Scenario: Slot handed to the head
- **WHEN** `max_parallel = 2`, the jobs of A and B are parked, A's gate is admitted and waits for a slot, and the slot holder C's next start waits behind A
- **THEN** C's job parks and A's gate starts in its slot
