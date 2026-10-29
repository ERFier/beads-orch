## ADDED Requirements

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

## MODIFIED Requirements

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
