# parallel-dispatch Specification

## Purpose
TBD - created by archiving change parallel-dispatch. Update Purpose after archive.

## Requirements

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

### Requirement: A job owns its ticket, target branch or pipeline
A job SHALL own its ticket, the target branch of its merges, or its repo's pipeline, and no second job SHALL start on an owned ticket, target or pipeline. Merges into one target branch SHALL run one after another in merge-pass order; merges into different targets MAY run at once. orch SHALL record each running job in the state map `runs` while it runs and SHALL remove the entry when it ends.

#### Scenario: Ticket not started twice
- **WHEN** ticket A's job runs and a stale `bd ready` row still lists A
- **THEN** orch does not start a second job for A

#### Scenario: Merges into one target in order
- **WHEN** tickets A and B are approved for the same integration branch
- **THEN** B's merge gate starts only after A's merge ended

#### Scenario: Merges into different targets at once
- **WHEN** `max_parallel = 2`, `max_gates = 2` and tickets of two different changes are ready to merge into their integration branches
- **THEN** both merges may run at the same time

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

### Requirement: Resource needs are estimated from the journal
orch SHALL estimate the memory and CPU need of an agent run or gate from the last ten journal lines of the same work (role kind or gate stage), repo and tool that carry `peak_rss_mb` and `cpu_s`: memory as their mean peak memory times 1.25, CPU as their mean CPU time per second of duration times 1.25. For a gate, where such lines with the active gate profile exist, only those SHALL count; otherwise lines of any profile. Without such a line the fallback of REQ-550 SHALL apply.

#### Scenario: Estimate from history
- **WHEN** the last merge gates of repo `app` peaked at 1000, 1200 and 1400 MB
- **THEN** the memory estimate of the next merge gate of `app` is 1500 MB

#### Scenario: No history
- **WHEN** no journal line of any agent run in repo `app` has resource fields, and the next run is an `implement` run with tool `codex`
- **THEN** that run has no estimate

#### Scenario: Gates of the active profile
- **WHEN** the active profile sets `gate_workers = 4`, and the last merge gates of `app` used 6 cores per second without a profile and 2 cores per second with `workers 4, nice 0`
- **THEN** the CPU estimate of the next merge gate of `app` is 2.5 cores

#### Scenario: No gate of the active profile yet
- **WHEN** the active profile sets `gate_workers = 4` and no merge gate of `app` with that profile has resource fields
- **THEN** the estimate uses the last merge gates of `app` of any profile, as before

### Requirement: Admission control keeps the machine inside its limits
When another agent or gate of orch runs, an agent run or gate SHALL start only if: with `memory_reserve_mb`, `MemAvailable` minus the unused estimates of running starts and its own stays at or above the reserve and swap did not grow; with `cpu_target`, busy cores plus its estimate stay within that share of the cores; for a gate, the gate share holds; and, when a check applies, it has an estimate (REQ-550). When nothing else runs, it SHALL start. A check whose reading is unavailable SHALL be skipped.

#### Scenario: Memory would not fit
- **WHEN** `memory_reserve_mb = 512`, an agent runs, 1800 MB are available and the next merge gate's estimate is 1500 MB
- **THEN** the merge gate waits, and starts once the estimate fits

#### Scenario: Nothing else runs
- **WHEN** no agent or gate of orch runs and the next gate's estimate exceeds the free memory
- **THEN** the gate starts

#### Scenario: Unknown need waits
- **WHEN** an agent run of orch is running, the next gate has no estimate, and no gate line of its repo has resource fields
- **THEN** the gate starts only when no other agent or gate of orch runs

#### Scenario: New tool key under load
- **WHEN** `memory_reserve_mb = 512`, two agent runs and a gate of orch run, the next review runs on a tool with no journal line, and the fallback estimate of REQ-550 fits the free memory
- **THEN** the review starts without waiting for the other starts to end

#### Scenario: Platform without readings
- **WHEN** `memory_reserve_mb` is set and `/proc/meminfo` does not exist
- **THEN** the memory check is skipped and only the count limits apply

### Requirement: A waiting start is logged once per reason
A start that waits for a limit or for admission SHALL log one line naming the ticket or target, what waits and the reason, and SHALL log again only when its reason changes. orch SHALL serve waiting starts in the order they began to wait, except that a waiting release gate goes first (REQ-673) and holds other gates while it waits for gate room (REQ-674).

#### Scenario: Gate waits for memory
- **WHEN** ticket B's attempt gate waits for memory over three checks
- **THEN** the log has one line for B naming the attempt gate and the needed and free memory

#### Scenario: Gate held for a release
- **WHEN** ticket C's merge gate waits over three checks while the release gate of its repo waits with `max_gates 2 reached`
- **THEN** the log has one line `C: merge gate waits: waiting for release gate`

### Requirement: Each reader run has its own snapshot slot
A run that needs reference snapshots SHALL lease the lowest free snapshot slot for its duration: slot 0 at `<snapshot_root>/<repo>`, slot k at `<snapshot_root>/.slot-<k>/<repo>`, at most `max_parallel` slots. No slot SHALL be reset while leased. The loop's spec reads SHALL use slot 0 only while no job leases it.

#### Scenario: Two readers at once
- **WHEN** a review job and an answerer job run at the same time
- **THEN** they use different snapshot directories, and neither is reset during the other's run

#### Scenario: Serial paths unchanged
- **WHEN** `max_parallel = 1`
- **THEN** every reader run uses `<snapshot_root>/<repo>` as before

### Requirement: orch's bd calls run one at a time per database
`orch run` SHALL start at most one `bd` process per database at a time from all its jobs and the loop together. A deferred question notification SHALL be claimed under the state lock and sent once.

#### Scenario: Two jobs write one database
- **WHEN** two ticket jobs of repo `app` change ticket labels at the same moment
- **THEN** the fake `bd` sees the two calls one after another, never overlapping

#### Scenario: Notification claimed once
- **WHEN** a loop pass and a job both find a question with a deferred notification
- **THEN** exactly one of them sends it

### Requirement: A ticket whose run changed nothing waits until idle
When a ticket's job ends and the ticket is ready again with the same status, labels and state entry, orch SHALL log `<id>: run changed nothing, skipped until idle` once and SHALL NOT start it again until no job runs and nothing else can start.

#### Scenario: Retry without progress
- **WHEN** ticket A's job returns without a change and ticket B's job still runs
- **THEN** orch does not start A again until B ended and nothing else can start

### Requirement: Restarts and job failures wait for running jobs
When the pipeline asks for a restart, orch SHALL start no job and SHALL restart once no job runs. When a job fails with an unexpected error, orch SHALL log it with the ticket or target, keep its `runs` entry for recovery, start no further job, and exit non-zero once the other jobs ended.

#### Scenario: Restart after a release
- **WHEN** the release step asks for a restart while a ticket job runs
- **THEN** orch starts nothing new and restarts after that job ended

#### Scenario: One job crashes
- **WHEN** ticket A's job raises an unexpected error while ticket B's job runs
- **THEN** B finishes, orch exits non-zero, and the next start recovers A

### Requirement: A job claims a target before it moves it
Before the `release` step merges into `release_branch`, tags and merges back, it SHALL claim the target keys of `release_branch` and the base branch together. While a merge job into either branch runs it SHALL wait, log that once, and no new job on those keys SHALL start. A stop request SHALL end the wait with `wait`. The version, release gate and release commit SHALL run without the claim. Without a pool, or with `max_parallel = 1`, behaviour SHALL stay as before.

#### Scenario: Release waits for a merge gate
- **WHEN** `max_parallel = 2`, ticket A's merge job into `develop` runs its merge gate, and the pipeline reaches the merge of the release commit into `main`
- **THEN** orch logs `pipeline app: release waits for the merge queue of develop`, A merges into `develop` without a second merge gate, and then the release merges into `main` and back into `develop`

#### Scenario: Merge waits for the release
- **WHEN** `max_parallel = 2`, the release step waits for A's merge job into `develop`, and ticket B becomes ready to merge into `develop`
- **THEN** B's merge job starts only after the release step ended

#### Scenario: Release gate runs next to merges
- **WHEN** `max_parallel = 2` and the release gate of the `release` step runs
- **THEN** a merge job into `develop` may start and merge during that gate

#### Scenario: Stop while waiting
- **WHEN** a stop is requested while the release step waits for the merge queue of `develop`
- **THEN** the step ends with `wait`, `main`, `develop` and the tags are unchanged by it, and the next run resumes the release from its recorded state

#### Scenario: One job at a time
- **WHEN** `max_parallel = 1` and the release step runs
- **THEN** it does not wait and logs no release wait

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

### Requirement: An unknown need falls back to wider history
When a start's own key has no measured journal line, orch SHALL estimate its need from the last ten measured lines of the first non-empty set: for an agent run, the same work in the repo with any tool; then the same type (agent runs or gates) in the repo with any work and tool. Mean and margin SHALL be as for the own key. If no set has a line, the need SHALL stay unknown. (REQ-550)

#### Scenario: Same work, other tool
- **WHEN** no `review` run with tool `codex-terra` is measured in `app`, and the last `review` runs of `app` with other tools peaked at 400 and 600 MB
- **THEN** the memory estimate of the next `review` run on `codex-terra` in `app` is 625 MB

#### Scenario: Same type, other work
- **WHEN** no `merge` gate is measured in `app` with any profile, and the last gates of `app` of other stages peaked at 800 MB
- **THEN** the memory estimate of the next merge gate of `app` is 1000 MB

#### Scenario: Own key wins
- **WHEN** the own key has one measured line and other tools of the same work have ten
- **THEN** the estimate uses only the own key's line

#### Scenario: Other repos do not count
- **WHEN** repo `lib` has measured agent lines and repo `app` has none
- **THEN** the next agent run of `app` has no estimate

### Requirement: A fallback estimate is named
A memory or CPU reason of a start whose estimate comes from a fallback (REQ-550) SHALL name the source, as `(estimate from review runs of any tool)` for the same work or `(estimate from agent runs)` and `(estimate from gate runs)` for the same type, in the waiting line and in `orch status`. A start admitted with a fallback estimate SHALL log nothing extra. (REQ-551)

#### Scenario: Waiting with a fallback
- **WHEN** a `review` run on a tool without history waits for memory with an estimate from other `review` runs of its repo
- **THEN** its waiting line reads `memory: need 625 MB (estimate from review runs of any tool), free …`

#### Scenario: Own estimate
- **WHEN** a start waits for memory with an estimate from its own key
- **THEN** its waiting line names no source
