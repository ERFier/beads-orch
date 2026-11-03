# Design

## Context

Admission (ADR-0046, ADR-0049, ADR-0072) runs inside a job. `agents.run_agent` and `gitops._gate_once` enter `pool.admit(need, label)` before their process starts. `Admission.admit` keeps a FIFO list of waiting starts. Each pass it computes a reason for every waiting start (`Admission._reason`), admits the first one without a reason, and gives the others `waiting for earlier start`. The job thread blocks meanwhile. `Pool.free_slots` counts every running job of a kind outside `SLOT_FREE_KINDS`, so a blocked job holds its slot. The scheduler in `loop.py` starts new jobs while `jobs.free_slots()` is non-zero and otherwise sleeps in `jobs.wait(timeout)` until a job ends.

For a gate, `_reason` picks `gate_cpu_target` (else `cpu_target`) as the target and compares `max(load1, sum of the estimates of all running starts) + need` with `cpus * target / 100`. ADR-0072 Decision 2 chose this and rejected "counting only gate load against the gate share". The user reversed that on 2026-11-01.

Candidates: `beads-orch-nmxu` (the slot) and `beads-orch-3ufu` (the share). Both change the same function and the same ADRs, so they go in one change.

Goals:
- A gate's share counts only gates; the machine check still covers every start.
- A start that waits in admission does not hold a slot another job could use.
- A waiting gate is not starved by a stream of agent runs.

Non-goals: a share for agents; per-stage or per-repo shares; throttling a running process; new settings; a new `pool.json` shape.

## Decisions

### Decision 1: The gate share counts the estimates of running gates only

With `gate_cpu_target` set, a gate is refused when `sum(estimate of each running gate) + need > cpus * gate_cpu_target / 100`. A running gate without an estimate counts 0, as running starts without an estimate count 0 in today's sum. Agent estimates, `load1` and load from outside orch are not part of this check. Load from outside orch is covered by Decision 2.

Rejected:
- Keeping `max(load1, …)` in the gate share (ADR-0072 Decision 2): agents and outside load then take the gate share. This produced the observed waits (`beads-orch-3ufu`) and contradicts the user decision.
- Splitting the load average by process kind: `/proc/loadavg` cannot be split, and reading every process group's CPU would start new readings that ADR-0046 kept out.

### Decision 2: The `cpu_target` check applies to every start, gates included

When `cpu_target` is set, every start (agent or gate) is refused when `max(load1, sum of the estimates of all running starts) + need > cpus * cpu_target / 100`, as agents are checked today. A gate passes only when both checks pass: the share first, then the machine. Without `gate_cpu_target`, a gate has only this check, exactly as today. With only `gate_cpu_target`, agents have no CPU check and gates only the share.

The early return and the "no estimate yet" rule apply when any CPU check applies to the start (for a gate: `gate_cpu_target` or `cpu_target`; for an agent: `cpu_target`), or `memory_reserve_mb` is set, as today.

Rejected: the share replacing the machine check for gates. Gates could then push the machine above `cpu_target` while agents run.

### Decision 3: Both CPU checks need a readable load average

As today, the CPU checks run only when `os.getloadavg` gives a value. The gate share does not use the value, but keeping the condition leaves the `machine-settings` doctor warning ("`gate_cpu_target` without a load average") true and the platforms behaviour unchanged.

Rejected: running the gate share without a load average. That changes the doctor check and the `office-hours` spec, which this change does not need.

### Decision 4: The reason names the check that refused

- The gate share: `cpu: gates <x> of <y> cores, need <x>, gate share <n> %`, with `<x>` the running gates' estimates, `<y>` `cpus * gate_cpu_target / 100`, both to one decimal.
- The machine check: `cpu: busy <x> of <n> cores, need <x>, target <n> %`, for agents and gates.
- The reason `… gate target <n> %` goes away.

The reasons stay one line each, logged once per change (REQ-268), and appear in `pool.json` and the `Waiting` lines of `orch status` with the same fields.

Rejected: one combined reason with both numbers. It is longer, and the log then no longer shows which limit to raise.

### Decision 5: A start that waits in admission parks its job

When `Admission.admit` finds a reason for a start at its first pass, it parks the start's job in the installed pool, by the thread that runs the job. A parked job does not count in `Pool.free_slots`. `Pool` notifies its condition, and `Pool.wait` returns when a job parks as well as when one ends, so the scheduler wakes and may start a job in the freed slot. Parking applies to every admission reason (`max_gates`, a tool's `max_parallel`, memory, swap, CPU, no estimate yet, waiting for an earlier start), not only to the resource checks.

A parked job keeps everything else: its keys (no second job on its ticket or target), its `runs` entry, its ticket status, its worktree and its `pool.json` line. A stop request while parked raises `StartCancelled` and reopens the ticket, as today. `pool.agent_jobs_running()` (the pipeline's agent hold, REQ-154 (i)) still counts parked ticket and summary jobs, because they still start an agent when admitted.

Rejected:
- Parking only for memory and CPU waits: a gate waiting for `max_gates` holds a slot the same way, and one rule is simpler to test and explain. The existing scenario "Second gate waits" changes its outcome accordingly.
- Ending the job and requeuing the ticket: the job would start again from the beginning, possibly re-running an agent, and would need a recovery path for a half-done ticket.
- Raising `max_parallel` instead: the operator then has to oversize the limit, and it no longer bounds the agent runs.

### Decision 6: Parking needs `max_parallel` ≥ 2 and is bounded by it

No job parks when the active `max_parallel` is 1, so the serial loop keeps its order (REQ-263 "Default stays serial"). With a slot count of 1, only one counted job runs, so a start there waits only for the slot-free pipeline tick, which starts nothing; in practice nothing changes. At most `max_parallel` jobs are parked at once. A further start that must wait keeps its slot, as today. So at most `2 × max_parallel` counted jobs exist, half of them blocked.

Rejected:
- No bound: every ready ticket could become a parked job, each holding a worktree and an `in_progress` ticket without progress.
- At most one parked job: with `max_gates = 2` and two waiting gates, the second would hold a slot again.

### Decision 7: An admitted parked start goes before new jobs

When a parked start becomes the first admissible start in `Admission.admit` and the pool has no free slot, it does not start. Its reason becomes `waiting for a job slot`, it stays at the head of the admission order (later starts get `waiting for earlier start`), and the pool reserves the next free slot for it: `free_slots` subtracts the number of such starts, so the scheduler starts no new counted job. When a slot frees, the start unparks, takes the slot and runs. Several such starts take slots in the order they began to wait.

A later start of a job that still holds a slot and waits only behind such a head (`waiting for earlier start`) parks in turn, even when the bound of Decision 6 is reached; the reserved slot it frees goes to the head, which unparks at once, so the parked count is back within the bound. Without this exception, `max_parallel` parked jobs plus slot holders that all wait behind the head would deadlock.

When the reservation is held and the start's checks refuse it again at the next pass (for example the memory reading dropped), the reservation is released and the start goes back to its reason.

Rejected:
- Resuming over `max_parallel`: the limit would no longer bound the running work, which the memory reserve and the operator rely on.
- Age-based priority: it needs a wall-clock threshold, which the tests may not assert, and FIFO already gives a bound.

### Decision 8: Admission and Pool stay separate objects

`Admission` calls the module-level pool (`pool._pool`, installed by `loop` as today) through two small functions, `park()` and `unpark()` keyed by the current thread's job, and asks `slot_for_parked()` before it admits a parked start. Without an installed pool (unit tests, `orch doctor --gate`) parking is a no-op and admission behaves as today.

Rejected: merging admission into `Pool`. The pool owns keys and threads, admission owns readings and estimates (ADR-0046 Decision 3); the hook is narrower.

## Invariants

- No push, tag or branch move is added; branches still move only through `merge_into`; hooks never stopping the loop is untouched.
- Admission inputs remain numbers orch measures; no result-file field, ticket text or agent log line reaches them (ADR-0046 security paragraph, R-175).
- `max_parallel` still bounds the counted jobs that run a process; `max_gates` and tool limits are unchanged.
- A profile without `gate_cpu_target` and `max_parallel = 1` behaves exactly as before.
- `pool.json` keeps its fields; `state.json` keeps `runs` as is.

## Risks / Trade-offs

- **More tickets in progress.** Up to `max_parallel` parked jobs hold a ticket each. Mitigation: the bound of Decision 6; the `Waiting` lines show them.
- **Gates can push agents into the machine check.** With the share no longer counting agents, more gates may run, and agents then wait for `cpu_target`. This is the intended trade (the user's meaning of the key); the Workflow follow-up counts agent CPU waits.
- **A gate grows beyond its estimate.** Unchanged from ADR-0072; `gate_workers` caps it.
- **A parked start blocks new jobs while it waits for a slot.** That is the starvation guard; it ends when any counted job ends or parks.

## Migration

None. No key, field or file changes. Rollback reverts the change merge; a profile with `gate_cpu_target` then admits gates by the old rule again.
