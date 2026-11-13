# ADR-0098: Pool admission: the gate share counts only gates, and a waiting start parks its job

Status: Accepted · Date: 2026-11-02 · Candidates `beads-orch-nmxu`, `beads-orch-3ufu` · Spec `openspec/changes/pool-admission` · Amends [ADR-0046](0046-parallel-dispatch.md) (a start that waits in admission no longer keeps its job slot: Decisions 5–7) and [ADR-0072](0072-gate-cpu-share.md) Decision 2 (the gate share counts only running gates) and Decision 4 (the waiting-reason texts) · Builds on [ADR-0049](0049-gate-profile-journal.md) (gate estimates), [ADR-0045](0045-office-hours.md) (machine settings profiles), [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) (`merge_into`), [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0146](0146-release-gate-first.md) (D7): FIFO except a waiting release gate, which goes first; [ADR-0171](0171-status-parked-jobs.md): lifts the non-goals on parked jobs in orch status and the pool.json shape.

## Context

Admission ([ADR-0046](0046-parallel-dispatch.md), [ADR-0049](0049-gate-profile-journal.md), [ADR-0072](0072-gate-cpu-share.md)) runs inside a job. `agents.run_agent` and `gitops._gate_once` enter `pool.admit(need, label)` before their process starts. `Admission.admit` keeps a FIFO list of waiting starts. Each pass it computes a reason for every waiting start (`Admission._reason`), admits the first one without a reason, and gives the others `waiting for earlier start`. The job thread blocks meanwhile. `Pool.free_slots` counts every running job of a kind outside `SLOT_FREE_KINDS`, so a blocked job holds its slot. The scheduler in `loop.py` starts new jobs while `jobs.free_slots()` is non-zero and otherwise sleeps in `jobs.wait(timeout)` until a job ends.

For a gate, `_reason` picks `gate_cpu_target` (else `cpu_target`) as the target and compares `max(load1, sum of the estimates of all running starts) + need` with `cpus * target / 100`. ADR-0072 Decision 2 chose this and rejected "counting only gate load against the gate share".

Observations (proposal "Why", all of 2026-11-01). **These figures are reported by the candidates and were not measured again** for this ADR:

- **A waiting gate keeps its job slot** (`beads-orch-nmxu`, from the supervisor follow-up `beads-orch-mzoc`). During a trial with `gate_cpu_target = 60`, gates waited for CPU admission. The log had 3773 lines `<id>: attempt/merge gate waits: cpu: …` in 8.3 hours. Each waiting gate kept one of the three `max_parallel` slots, as `docs/architecture.md` (Admission) says: "A refused start waits inside its job (its slot stays taken)". At 18:58 the jobs were `i9n8.1` (merge gate running) and `78uk.1.1` (attempt gate waiting on cpu). Only one slot was left for agents, although 21 tickets were ready and the load was about 2 of 6 cores. Agent runs fell from 339 in the 24 hours before to 54 in those 8.3 hours.
- **`gate_cpu_target` limits the whole machine, not the gates' share** (`beads-orch-3ufu`). Agents, the lag of the load average and processes outside orch all count against the gate share. Example from the candidate: 6 cores, `gate_cpu_target = 60` (3.6 cores), a running merge gate estimated at 2.1, two agents at 0.3 each and a load average of 2.2 give busy 2.7. A new gate that needs 2.0 gives 4.7 > 3.6 and waits. `docs/extending.md` says gates "use this CPU share"; the code does not do that.
- **User decision of 2026-11-01:** `gate_cpu_target` means a share of the cores for gates. Agent load and load from outside orch do not count against it. The machine-wide check against `cpu_target` still applies to every start. This reverses ADR-0072 Decision 2: its rejected alternative "counting only gate load against the gate share" becomes the decision.

**No saving is claimed.** This ADR claims no more agent runs and no fewer waits. Its requirements say which check refuses a start and who holds a slot while a start waits. The Workflow follow-up of `openspec/changes/pool-admission/tasks.md` measures it after the release: for 24 hours with `gate_cpu_target` set again on the 6-core machine, the agent runs, the `gate waits: cpu:` lines by reason (`gates …` against `busy …`) and the `waiting for a job slot` lines, compared with the figures above; and the merge latency against the week before, to see that parked gates are not starved.

The two candidates change the same function and the same ADRs, so they go in one change. This ADR takes the candidates `beads-orch-nmxu` and `beads-orch-3ufu`.

Goals:
- a gate's share counts only gates; the machine check still covers every start;
- a start that waits in admission does not hold a slot another job could use;
- a waiting gate is not starved by a stream of agent runs.

Non-goals: a share for agents; per-stage or per-repo shares; throttling a running process that grows beyond its estimate (`gate_workers` stays the tool for that); splitting the load average by kind of process; showing parked jobs separately in the `Jobs` block of `orch status` (the `Waiting` line already shows the start and its reason); new settings; a new `pool.json` shape.

*Amendment 2026-11-12:* Amended by [ADR-0171](0171-status-parked-jobs.md) (status parked jobs): the Non-goals "showing parked jobs separately in the `Jobs` block of `orch status`" and "a new `pool.json` shape" are lifted. A parked `pool.json` row adds `job`, `parked` and `parked_since`; the `Jobs` heading counts counted and parked jobs; `orch status --json` is added. Older rows read as not parked.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/pool-admission`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/pool-admission). The ADDED requirements have the reserved ids REQ-508 and REQ-509, each with class `spec` in the Requirement index. The MODIFIED requirements keep their names, ids and every scenario name.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-508 | A start waiting in admission parks its job | parallel-dispatch | ADDED |
| REQ-509 | A parked start goes before new jobs | parallel-dispatch | ADDED |
| REQ-263 | Work runs as jobs in a worker pool (a parked job does not count) | parallel-dispatch | MODIFIED |
| REQ-265 | Gates and tools have their own limits (a start over a limit parks its job; "Second gate waits" changes its outcome) | parallel-dispatch | MODIFIED |
| REQ-267 | Admission control keeps the machine inside its limits (for a gate, the gate share holds) | parallel-dispatch | MODIFIED |
| REQ-355 | Gates have their own CPU share (only running gates count; `cpu_target` still applies; new reason) | parallel-dispatch | MODIFIED |

## Decision

### Decision 1: The gate share counts the estimates of running gates only (REQ-355)

With `gate_cpu_target` set, a gate is refused when `sum(estimate of each running gate) + need > cpus * gate_cpu_target / 100`. A running gate without an estimate counts 0, as running starts without an estimate count 0 in today's sum. Agent estimates, `load1` and load from outside orch are not part of this check. Load from outside orch is covered by Decision 2.

Rejected:
- Keeping `max(load1, …)` in the gate share (ADR-0072 Decision 2): agents and outside load then take the gate share. This produced the observed waits (`beads-orch-3ufu`) and contradicts the user decision.
- Splitting the load average by process kind: `/proc/loadavg` cannot be split, and reading every process group's CPU would start new readings that ADR-0046 kept out.

### Decision 2: The `cpu_target` check applies to every start, gates included (REQ-267, REQ-355)

When `cpu_target` is set, every start (agent or gate) is refused when `max(load1, sum of the estimates of all running starts) + need > cpus * cpu_target / 100`, as agents are checked today. A gate passes only when both checks pass: the share first, then the machine. Without `gate_cpu_target`, a gate has only this check, exactly as today. With only `gate_cpu_target`, agents have no CPU check and gates only the share.

The early return and the "no estimate yet" rule apply when any CPU check applies to the start (for a gate: `gate_cpu_target` or `cpu_target`; for an agent: `cpu_target`), or `memory_reserve_mb` is set, as today.

Rejected: the share replacing the machine check for gates. Gates could then push the machine above `cpu_target` while agents run.

### Decision 3: Both CPU checks need a readable load average

As today, the CPU checks run only when `os.getloadavg` gives a value. The gate share does not use the value, but keeping the condition leaves the `machine-settings` doctor warning ("`gate_cpu_target` without a load average") true and the platform behaviour unchanged.

Rejected: running the gate share without a load average. That changes the doctor check and the `office-hours` spec, which this change does not need.

### Decision 4: The reason names the check that refused (REQ-355)

- The gate share: `cpu: gates <x> of <y> cores, need <x>, gate share <n> %`, with `<x>` the running gates' estimates, `<y>` `cpus * gate_cpu_target / 100`, both to one decimal.
- The machine check: `cpu: busy <x> of <n> cores, need <x>, target <n> %`, for agents and gates.
- The reason `cpu: busy <x> of <n> cores, need <x>, gate target <n> %` (ADR-0072 Decision 4) goes away.
- New for Decision 7: `waiting for a job slot`.

The reasons stay one line each, logged once per change (REQ-268), and appear in `pool.json` and the `Waiting` lines of `orch status` with the same fields.

Rejected: one combined reason with both numbers. It is longer, and the log then no longer shows which limit to raise.

### Decision 5: A start that waits in admission parks its job (REQ-508, REQ-263, REQ-265)

When `Admission.admit` finds a reason for a start at its first pass, it parks the start's job in the installed pool, by the thread that runs the job. A parked job does not count in `Pool.free_slots`. `Pool` notifies its condition, and `Pool.wait` returns when a job parks as well as when one ends, so the scheduler wakes and may start a job in the freed slot. Parking applies to every admission reason (`max_gates`, a tool's `max_parallel`, memory, swap, CPU, no estimate yet, waiting for an earlier start), not only to the resource checks.

A parked job keeps everything else: its keys (no second job on its ticket or target), its `runs` entry, its ticket status, its worktree and its `pool.json` line. A stop request while parked raises `StartCancelled` and reopens the ticket, as today. `pool.agent_jobs_running()` (the pipeline's agent hold, REQ-154 (i)) still counts parked ticket and summary jobs, because they still start an agent when admitted.

Rejected:
- Parking only for memory and CPU waits: a gate waiting for `max_gates` holds a slot the same way, and one rule is simpler to test and explain. The existing scenario "Second gate waits" changes its outcome accordingly.
- Ending the job and requeuing the ticket: the job would start again from the beginning, possibly re-running an agent, and would need a recovery path for a half-done ticket.
- Raising `max_parallel` instead: the operator then has to oversize the limit, and it no longer bounds the agent runs.

### Decision 6: Parking needs `max_parallel` ≥ 2 and is bounded by it (REQ-508)

No job parks when the active `max_parallel` is 1, so the serial loop keeps its order (REQ-263 "Default stays serial"). With a slot count of 1, only one counted job runs, so a start there waits only for the slot-free pipeline tick, which starts nothing; in practice nothing changes. At most `max_parallel` jobs are parked at once. A further start that must wait keeps its slot, as today. So at most `2 × max_parallel` counted jobs exist, half of them blocked.

Rejected:
- No bound: every ready ticket could become a parked job, each holding a worktree and an `in_progress` ticket without progress.
- At most one parked job: with `max_gates = 2` and two waiting gates, the second would hold a slot again.

### Decision 7: An admitted parked start goes before new jobs (REQ-509)

When a parked start becomes the first admissible start in `Admission.admit` and the pool has no free slot, it does not start. Its reason becomes `waiting for a job slot`, it stays at the head of the admission order (later starts get `waiting for earlier start`), and the pool reserves the next free slot for it: `free_slots` subtracts the number of such starts, so the scheduler starts no new counted job. When a slot frees, the start unparks, takes the slot and runs. Several such starts take slots in the order they began to wait.

A later start of a job that still holds a slot and waits only behind such a head (`waiting for earlier start`) parks in turn, even when the bound of Decision 6 is reached; the reserved slot it frees goes to the head, which unparks at once, so the parked count is back within the bound. Without this exception, `max_parallel` parked jobs plus slot holders that all wait behind the head would deadlock.

When the reservation is held and the start's checks refuse it again at the next pass (for example the memory reading dropped), the reservation is released and the start goes back to its reason.

Rejected:
- Resuming over `max_parallel`: the limit would no longer bound the running work, which the memory reserve and the operator rely on.
- Age-based priority: it needs a wall-clock threshold, which the tests may not assert, and FIFO already gives a bound.

*Amendment 2026-11-07:* Amended by [ADR-0146](0146-release-gate-first.md) (release gate first): "the order they began to wait" is first in, first out except a waiting release gate, which goes first (REQ-673); an admitted parked release gate becomes the head with `waiting for a job slot` like any other start. Parking and the slot reservation are unchanged.

### Decision 8: Admission and Pool stay separate objects

`Admission` calls the module-level pool (`pool._pool`, installed by `loop` as today) through two small functions, `park()` and `unpark()` keyed by the current thread's job, and asks `slot_for_parked()` before it admits a parked start. Without an installed pool (unit tests, `orch doctor --gate`) parking is a no-op and admission behaves as today.

Rejected: merging admission into `Pool`. The pool owns keys and threads, admission owns readings and estimates (ADR-0046 Decision 3); the hook is narrower.

## What this amends

- **[ADR-0046](0046-parallel-dispatch.md):** "a refused start waits inside its job (its slot stays taken)" no longer holds for `max_parallel` ≥ 2. A waiting start parks its job (Decision 5), parking is bounded by `max_parallel` (Decision 6), and an admitted parked start takes the next free slot before new jobs (Decision 7). `max_parallel` still bounds the counted jobs that run a process.
- **[ADR-0072](0072-gate-cpu-share.md) Decision 2:** the gate share counts only the running gates' estimates (Decision 1), and the `cpu_target` check now applies to gates as well (Decision 2). Its rejected alternative "counting only gate load against the gate share" becomes the decision, for the user decision of 2026-11-01. Its objection ("estimates alone ignore load from outside orch") is answered by keeping the machine check for every start.
- **[ADR-0072](0072-gate-cpu-share.md) Decision 4:** the reason texts are `cpu: gates <x> of <y> cores, need <x>, gate share <n> %`, `cpu: busy <x> of <n> cores, need <x>, target <n> %` and `waiting for a job slot`; `… gate target <n> %` goes away. ADR-0072 Decisions 1 and 3 (the key, its range, the rejection above `cpu_target`) are unchanged.

## Invariants

- No push, tag or branch move is added; branches still move only through `merge_into`; hooks never stopping the loop is untouched.
- Admission inputs remain numbers orch measures; no result-file field, ticket text or agent log line reaches them (ADR-0046 security paragraph, R-175).
- `max_parallel` still bounds the counted jobs that run a process; `max_gates` and tool limits are unchanged.
- A profile without `gate_cpu_target` and `max_parallel = 1` behaves exactly as before.
- `pool.json` keeps its fields; `state.json` keeps `runs` as is.

*Amendment 2026-11-12:* Amended by [ADR-0171](0171-status-parked-jobs.md) Decision 1: `pool.json` rows keep their five fields, and a parked row adds `job`, `parked` and `parked_since`. `state.json` `runs` is unchanged.

## Consequences and risks

- **New:** the waiting reasons `cpu: gates <x> of <y> cores, need <x>, gate share <n> %` and `waiting for a job slot`; the module functions `pool.park`, `pool.unpark`, `pool.slot_for_parked`. No new `orch.toml` key, machine-settings key, state field, result-file field, journal field, hook event, kind, CLI command or dependency; `pool.json` keeps its shape; `tests/fakes/` unchanged. *Amendment 2026-11-12:* the `pool.json` shape and the `orch status` `Jobs` block change by [ADR-0171](0171-status-parked-jobs.md).
- **Not breaking.** A profile without `gate_cpu_target` admits by the same checks as today. With `max_parallel = 1` no job parks. A profile with `gate_cpu_target` checks a gate against the new share and, when `cpu_target` is set, against `cpu_target`; this fixes the documented meaning of the key, so the fragments (docs ticket) are `fixed`.
- **Security.** No new risk: the change only decides when work that would run anyway starts, and who holds a slot meanwhile. It grants no code execution, path or privilege, and falls under the existing threat row for parallel-dispatch limits (R-175, Accepted (band)), as ADR-0072 did. No new `R-` id.
- **More tickets in progress.** Up to `max_parallel` parked jobs hold a ticket each. Mitigation: the bound of Decision 6; the `Waiting` lines show them.
- **Gates can push agents into the machine check.** With the share no longer counting agents, more gates may run, and agents then wait for `cpu_target`. This is the intended trade (the user's meaning of the key); the Workflow follow-up counts agent CPU waits.
- **A gate grows beyond its estimate.** Unchanged from ADR-0072; `gate_workers` caps it.
- **A parked start blocks new jobs while it waits for a slot.** That is the starvation guard; it ends when any counted job ends or parks.
- **No saving claimed** (see Context); the Workflow follow-up measures it.
- **Migration:** none. No key, field or file changes. Rollback reverts the change merge; a profile with `gate_cpu_target` then admits gates by the old rule again.

## Implementation guidance

The tasks of `openspec/changes/pool-admission/tasks.md` cut the work. No new module.

| Area | Module and files | Decision | Proving tests |
|---|---|---|---|
| ADR, index | this ADR; one `Amended by ADR-0098` line in ADR-0046 and ADR-0072; `docs/security/security-requirements.md` (REQ-508, REQ-509) | all | `tests/unit/test_req_index.py`, `tests/unit/test_docs_site.py` |
| CPU checks | `pool.Admission._reason(start, limits, r, swap) -> str`: gate share over `sum(s.need.cores or 0 for s in self._running if s.need.gate)`, then the machine check for every start; both only when `r.load1 is not None`; early return and "no estimate yet" when `memory_reserve_mb` or a CPU check applies to the start | 1–4 | `tests/unit/test_pool.py` (`test_req355_…`, every scenario of "Gates have their own CPU share"; `test_req267_…` unchanged) |
| Parking | `pool.Pool`: parked jobs keyed by thread id (`dict[int, Job]`), the set of parked jobs that hold a slot reservation; `counted_running`/`free_slots` leave parked jobs out and subtract reservations; `Pool.park() -> bool`, `Pool.unpark() -> None`, `Pool.slot_for_parked() -> bool`; every change notifies the condition and `Pool.wait` returns on a park; module functions `park() -> bool`, `unpark() -> None`, `slot_for_parked() -> bool` on `_pool`, no-ops (`False`/`None`/`True`) without one | 5, 6, 8 | `tests/unit/test_pool_jobs.py`, `tests/unit/test_pool.py` (`test_req508_…`, `test_req509_…`; `test_req263_…` unchanged) |
| Admit | `pool.Admission.admit`: park after the first pass that gives the start a reason; a parked first admissible start takes a slot through `slot_for_parked()` or waits with `waiting for a job slot` at the head; a start waiting only behind that head parks even at the bound; unpark in the `finally` path (run, `StartCancelled`, exception) | 5–8 | `tests/unit/test_pool.py` (`test_req509_…`, stop while parked raises `StartCancelled`) |
| Scheduler | `loop.py`: wake from `jobs.wait` on a park and offer jobs in the usual order; parked keys still block a second job | 5 | `tests/integration/test_pool_loop.py` (`test_req508_agent_starts_while_a_gate_waits`, `test_req265_second_gate_waits`), ordered by events, never by durations; `tests/e2e/test_flow_parallel.py` unchanged |
| Docs | `docs/architecture.md` (Admission, `pool.py` row), `docs/extending.md` (`max_gates`, `gate_cpu_target`, "Parallel runs", `Waiting` reasons); fragments `+beads-orch-3ufu.fixed.md`, `+beads-orch-nmxu.fixed.md` | all | `tests/unit/test_docs_site.py`, `tests/unit/test_docs_reference.py` |

Error paths: a stop request while parked raises `StartCancelled` and reopens the ticket (unchanged path); an exception inside the admitted block unparks and releases any reservation in the `finally` block before the job ends; a reservation whose start is refused again at the next pass is released and the start returns to its reason; without an installed pool every park call is a no-op and admission is unchanged. The admission and scheduler tickets touch no subprocess, git operation, agent output or gate command, so they are not `security-sensitive`.
