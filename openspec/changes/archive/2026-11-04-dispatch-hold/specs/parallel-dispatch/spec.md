## MODIFIED Requirements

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

## ADDED Requirements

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
