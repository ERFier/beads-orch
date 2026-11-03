# Proposal

## Why

- **A waiting gate keeps its job slot.** On 2026-11-01, during a trial with `gate_cpu_target = 60`, gates waited for CPU admission. The log had 3773 lines `<id>: attempt/merge gate waits: cpu: …` in 8.3 hours. Each waiting gate kept one of the three `max_parallel` slots, as `docs/architecture.md` (Admission) says: "A refused start waits inside its job (its slot stays taken)". At 18:58 the jobs were `i9n8.1` (merge gate running) and `78uk.1.1` (attempt gate waiting on cpu). Only one slot was left for agents, although 21 tickets were ready and the load was about 2 of 6 cores. Agent runs fell from 339 in the 24 hours before to 54 in those 8.3 hours (`beads-orch-nmxu`, from the supervisor follow-up `beads-orch-mzoc`).
- **`gate_cpu_target` limits the whole machine, not the gates' share.** `pool.Admission._reason` checks a gate against `busy = max(load1, sum of the estimates of all running starts)`. Agents, the lag of the load average and processes outside orch all count against the gate share. Example from the candidate: 6 cores, `gate_cpu_target = 60` (3.6 cores), a running merge gate estimated at 2.1, two agents at 0.3 each and a load average of 2.2 give busy 2.7. A new gate that needs 2.0 gives 4.7 > 3.6 and waits. `docs/extending.md` says gates "use this CPU share"; the code does not do that (`beads-orch-3ufu`).
- **User decision of 2026-11-01:** `gate_cpu_target` means a share of the cores for gates. Agent load and load from outside orch do not count against it. The machine-wide check against `cpu_target` still applies to every start.
- **The saving is a hypothesis.** The figures above come from the candidates and were not measured again for this proposal. This change claims no more agent runs and no fewer waits. Its requirements say which check refuses a start and who holds a slot while a start waits. The Workflow follow-up measures agent runs per day and gate waits after the release.

Candidates: beads-orch-nmxu, beads-orch-3ufu

This change takes the candidates `beads-orch-nmxu` and `beads-orch-3ufu`.

## What Changes

- **The gate share counts only gates (REQ-355 modified, REQ-267 modified).** With `gate_cpu_target`, a gate is admitted only when the estimates of the running gates plus its own estimate stay within `gate_cpu_target` percent of the cores. Agent estimates, the load average and load from outside orch do not count against the share. The `cpu_target` check (busy cores = the larger of the load average and the estimates of all running starts) still applies to every start, gates included. Without `gate_cpu_target`, a gate is checked against `cpu_target` alone, as today.
- **The waiting reason names the check.** A gate refused by its share logs `cpu: gates <x> of <y> cores, need <x>, gate share <n> %`. A start refused by the machine check logs `cpu: busy <x> of <n> cores, need <x>, target <n> %`, as an agent run does today. The reason `… gate target <n> %` goes away.
- **A waiting start parks its job (REQ-508).** With `max_parallel` of 2 or more, an agent run or gate that cannot start at its first admission check parks its job while it waits. A parked job does not count against `max_parallel`, so orch may start another job in its slot. At most `max_parallel` jobs are parked at once; a further waiting start keeps its slot, as today. A parked job keeps its keys, its `runs` entry and its line in `<data>/pool.json`.
- **A parked start goes before new jobs (REQ-509).** When a parked start is admitted but every slot is taken, it waits with the reason `waiting for a job slot`, and orch starts no new counted job. The next slot that frees goes to it. Parked starts resume in the order they began to wait, so a merge does not wait forever behind a stream of agent runs.
- **Modified requirements of `parallel-dispatch`:** "Work runs as jobs in a worker pool" (REQ-263: a parked job does not count), "Gates and tools have their own limits" (REQ-265: a start over a limit parks its job; the scenario "Second gate waits" changes its outcome), "Admission control keeps the machine inside its limits" (REQ-267) and "Gates have their own CPU share" (REQ-355).
- **Docs.** ADR-0098 (amends ADR-0046 and ADR-0072); `docs/architecture.md` (Admission, module map); `docs/extending.md` (`max_gates`, `gate_cpu_target` rows and the section "Parallel runs"); the requirement index; two `fixed` fragments.

New: the waiting reasons `cpu: gates <x> of <y> cores, need <x>, gate share <n> %` and `waiting for a job slot`. No new `orch.toml` key, machine-settings key, state field, result-file field, journal field, hook event, CLI command or dependency. `<data>/pool.json` keeps its shape.

Not breaking: a profile without `gate_cpu_target` admits by the same checks as today. With `max_parallel = 1` no job parks. A profile with `gate_cpu_target` checks a gate against the new share and, when `cpu_target` is set, against `cpu_target`; this fixes the documented meaning of the key (ADR-0072 Decision 2 is amended), so the fragments are `fixed`.

Out of scope:
- A CPU share for agent runs, or a per-stage or per-repo gate share.
- Throttling a running gate that grows beyond its estimate (`gate_workers` stays the tool for that).
- Splitting the load average by kind of process.
- Showing parked jobs separately in the `Jobs` block of `orch status`. The `Waiting` line already shows the start and its reason.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `parallel-dispatch`:
  - MODIFIED "Work runs as jobs in a worker pool" (REQ-263), "Gates and tools have their own limits" (REQ-265), "Admission control keeps the machine inside its limits" (REQ-267) and "Gates have their own CPU share" (REQ-355);
  - ADDED "A start waiting in admission parks its job" (REQ-508) and "A parked start goes before new jobs" (REQ-509).

## Impact

- **Code:** `src/beads_orch/pool.py` (`Admission._reason`: the two CPU checks and their reasons; `Pool`: parked jobs, the slot count, the slot reservation of an admitted parked start; `Admission.admit`: park on the first refusal, resume through the pool); `src/beads_orch/loop.py` (the scheduler wakes when a job parks and starts no new job while a parked start waits for a slot).
- **Tests:** `tests/unit/test_pool.py` and `tests/unit/test_pool_jobs.py` (in-process, readings and limits stubbed); `tests/integration/test_pool_loop.py` (one test with the fake agent and a gate wrapper: an agent run starts while another ticket's gate waits).
- **Invariants:** no push, tag or branch move is added; branches still move only through `merge_into`; hooks never stopping the loop is untouched. Admission inputs stay numbers orch measures (ADR-0046). The pipeline's agent hold (REQ-154 (i)) still counts parked ticket and summary jobs, because they may still start an agent.
