# parallel-dispatch Specification

## Purpose
TBD - created by archiving change parallel-dispatch. Update Purpose after archive.

## Requirements

### Requirement: Work runs as jobs in a worker pool
`orch run` SHALL run ticket processing, the merges into one target branch, a repo's pipeline step and the approval summary as jobs, at most the active profile's `max_parallel` at once (default 1). In each pass it SHALL offer jobs in the order merges, summary, pipeline steps, tickets in dispatch order. Holds and `wip_limit` SHALL apply at each start. With `max_parallel = 1` it SHALL run one job at a time in the order of the serial loop.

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
At most the active profile's `max_gates` gates (default 1) SHALL run at once, of every gate kind. At most `[tools.<name>] max_parallel` agent runs of that tool SHALL run at once (default no limit). A gate or agent run over a limit SHALL wait inside its job. `orch run` SHALL reject a `max_parallel` or `max_gates` below 1 and a tool `max_parallel` that is not an integer ≥ 1, naming the key.

#### Scenario: Second gate waits
- **WHEN** `max_parallel = 2`, `max_gates = 1`, and ticket A's merge gate runs when ticket B's attempt gate is due
- **THEN** B's gate starts only after A's gate ended, and B's job keeps its slot

#### Scenario: Tool limit
- **WHEN** `[tools.claude-opus] max_parallel = 1` and two ticket jobs both select `claude-opus`
- **THEN** the second agent run starts only after the first ended

#### Scenario: Invalid tool limit
- **WHEN** `orch.toml` sets `[tools.claude-opus] max_parallel = 0`
- **THEN** `orch run` exits 2 with a message naming `tools.claude-opus.max_parallel`

### Requirement: Resource needs are estimated from the journal
orch SHALL estimate the memory and CPU need of an agent run or gate from the last ten journal lines of the same work (role kind or gate stage), repo and tool that carry `peak_rss_mb` and `cpu_s`: memory as their mean peak memory times 1.25, CPU as their mean CPU time per second of duration times 1.25. For a gate, where such lines with the active gate profile exist, only those SHALL count; otherwise lines of any profile. Without such a line the start SHALL have no estimate.

#### Scenario: Estimate from history
- **WHEN** the last merge gates of repo `app` peaked at 1000, 1200 and 1400 MB
- **THEN** the memory estimate of the next merge gate of `app` is 1500 MB

#### Scenario: No history
- **WHEN** no journal line of an `implement` run with tool `codex` in repo `app` has resource fields
- **THEN** that run has no estimate

#### Scenario: Gates of the active profile
- **WHEN** the active profile sets `gate_workers = 4`, and the last merge gates of `app` used 6 cores per second without a profile and 2 cores per second with `workers 4, nice 0`
- **THEN** the CPU estimate of the next merge gate of `app` is 2.5 cores

#### Scenario: No gate of the active profile yet
- **WHEN** the active profile sets `gate_workers = 4` and no merge gate of `app` with that profile has resource fields
- **THEN** the estimate uses the last merge gates of `app` of any profile, as before

### Requirement: Admission control keeps the machine inside its limits
When another agent or gate of orch runs, an agent run or gate SHALL start only if: with `memory_reserve_mb`, `MemAvailable` minus the unused estimates of running starts minus its own estimate stays at or above the reserve and swap use did not grow; with a CPU target for the start (`cpu_target` for an agent run; `gate_cpu_target`, else `cpu_target`, for a gate), busy cores plus its estimate stay within that percentage of the cores; and, when either check applies to it, it has an estimate. When nothing else runs, it SHALL start. A check whose reading is unavailable SHALL be skipped.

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

### Requirement: A waiting start is logged once per reason
A start that waits for a limit or for admission SHALL log one line naming the ticket or target, what waits and the reason, and SHALL log again only when its reason changes. orch SHALL serve waiting starts in the order they began to wait.

#### Scenario: Gate waits for memory
- **WHEN** ticket B's attempt gate waits for memory over three checks
- **THEN** the log has one line for B naming the attempt gate and the needed and free memory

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
A profile MAY set `gate_cpu_target`, a percentage. When it is set, the CPU check of admission SHALL admit a gate only if busy cores plus the gate's estimate stay within `gate_cpu_target` percent of the cores, and SHALL keep `cpu_target` for agent runs. When it is unset, a gate SHALL use `cpu_target` as before. When only `gate_cpu_target` is set, agent runs SHALL have no CPU check. A gate refused by its share SHALL give the reason `cpu: busy <x> of <n> cores, need <x>, gate target <n> %`.

#### Scenario: Gate waits, agent starts
- **WHEN** `cpu_target = 90` and `gate_cpu_target = 60` on 6 cores, a merge gate runs, the load average is 3.5, the next attempt gate needs 1.0 core and an agent run needs 0.4
- **THEN** the attempt gate waits with `cpu: busy 3.5 of 6 cores, need 1.0, gate target 60 %`, and the agent run starts

#### Scenario: Without the key nothing changes
- **WHEN** `cpu_target = 90` and no `gate_cpu_target` on 6 cores, a merge gate runs, the load average is 3.5 and the next attempt gate needs 1.0 core
- **THEN** the attempt gate starts, as before this change

#### Scenario: Only gates limited
- **WHEN** `gate_cpu_target = 60` and no `cpu_target` and no `memory_reserve_mb`, a gate runs, and the next agent run has no estimate
- **THEN** the agent run starts without waiting for an estimate

#### Scenario: A gate alone still runs
- **WHEN** `gate_cpu_target = 10` and nothing else of orch runs
- **THEN** the next gate starts whatever its estimate
