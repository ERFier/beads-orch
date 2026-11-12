# ADR-0072: Gates have their own CPU share (`gate_cpu_target`)

Status: Accepted · Date: 2026-10-29 · Ticket `beads-orch-v7n6` · Spec `openspec/changes/gate-cpu-share` · Amends ADR-0046 (admission) · Builds on ADR-0045 (machine settings file), ADR-0049 (gate estimates per profile)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0098](0098-pool-admission.md) (D2, D4): gate share counts only running gates; cpu_target also for gates; new reason texts.

Amended by ADR-0098 (Decisions 1, 2 and 4, 2026-11-02): the gate share counts only the running gates' estimates and `cpu_target` still applies to gates (Decision 2 here); the reasons are `cpu: gates <x> of <y> cores, need <x>, gate share <n> %` and `cpu: busy <x> of <n> cores, need <x>, target <n> %`, and `… gate target <n> %` goes away (Decision 4 here).

## Context

- **Admission today (ADR-0046).** Every agent run and every gate of a stage passes `pool.Admission.admit`. When another start runs and the active profile sets `cpu_target`, `Admission._reason` computes

  ```
  busy = max(load1, sum of the running starts' core estimates)
  refuse if busy + need.cores > cpus * cpu_target / 100
  ```

  for agents and gates alike. `need.gate` already tells the two apart (it drives `max_gates`). The profile comes from the machine settings file (ADR-0045, `schedule.load`), whose integer keys are checked by `schedule._integer` with a range table. `schedule.Active` carries the active profile's limits, `schedule._label` lists them for `orch status` and the `machine-settings` doctor check, and `doctor` warns when `cpu_target` is set but `os.getloadavg` is missing. Gate core estimates are kept per profile (ADR-0049).
- **Observed on 2026-10-29 on the 6-core VM**, from the journal (`cpu_s / duration_s`): agent runs use few cores (work runs median 0.17, p90 0.60; review 0.05), gates many (integration median 2.42, p90 3.66; full 2.26; attempt 0.96, p90 2.56). The 1-minute load average, which CPU admission counts, is pushed to 5–6.7 of 6 cores by a gate's pytest workers. That day the log had 94 lines `agent run waits: cpu: busy 6.4 of 6 cores, need 0.4, target 90 %` for 5 tickets, and 127 gate CPU waits. With `max_gates = 2` (set 2026-10-29 20:50) and more tickets in parallel, gates can keep the machine busy all day and agents stop starting.
- **Agents are the work, gates the check.** An agent that needs 0.2 cores should not wait for a gate's six workers.
- **The existing knobs do not separate them.** `gate_workers` slows every gate; `nice` applies to agents and gates alike; `cpu_target` treats both the same.
- **The saving is a hypothesis until measured.** The counts above are one day's observation. The requirements claim no fewer waits and no shorter runs; they describe which CPU target a start is checked against. A profile without the new key keeps its admission exactly. The Workflow follow-up counts the agent CPU waits per day (and merge latency) before and after a machine sets the key.

This ADR takes the candidate `beads-orch-v7n6`. Requirements: REQ-355 (ADDED, `parallel-dispatch`: Gates have their own CPU share); MODIFIED REQ-267 (`parallel-dispatch`: Admission control keeps the machine inside its limits), REQ-256 (`office-hours`: The settings file is checked) and REQ-262 (`office-hours`: Status and doctor show the schedule).

Goals: let a machine reserve CPU headroom for agent runs by admitting gates against a lower target; no change for a profile without the new key. Non-goals: changing how busy cores are measured, the estimate or the count limits; throttling a running gate (a gate admitted under its share may still grow beyond its estimate); a share for agents, per-stage or per-repo gate shares.

## Decision

### Decision 1: One profile key `gate_cpu_target`, a percentage like `cpu_target`

The key sits in a profile of the machine settings file next to `cpu_target`: an integer 10–100, checked by `schedule._integer` with the same range. It is a machine setting, not `orch.toml`, because CPU capacity belongs to the machine (ADR-0045) and windows may want a different share at night.

Rejected:

- a share in cores (`gate_cores = 4`): `cpu_target` is a percentage; two units for one check confuse;
- a share as a fraction of `cpu_target` (`gate_cpu_share = 0.7`): one more indirection to compute the effective limit;
- an `orch.toml` key: the limit is the machine's, and several workspaces may share one machine;
- lowering `cpu_target` for agents only (reversing the roles): the ticket asks gates to yield, and the existing key keeps its meaning for agents.

### Decision 2: A gate's CPU check uses `gate_cpu_target`; an agent's uses `cpu_target`

In `Admission._reason` the CPU target of a start is `limits.gate_cpu_target` when `need.gate` and the key is set, else `limits.cpu_target`. Busy cores and the comparison stay as they are. The check runs when that target is set and the load average is readable. A gate is every start that enters admission as one: attempt, rerun, merge, release and pipeline `command:` steps.

- Unset `gate_cpu_target`: gates use `cpu_target`, the behaviour before this change (default = `cpu_target`, as the candidate asks).
- `gate_cpu_target` without `cpu_target`: gates have a CPU check, agents none. This follows from "each key limits its kind of start" and needs no special case.
- The early return "neither `memory_reserve_mb` nor `cpu_target` set → admit" becomes "no memory reserve and no CPU target **for this start** → admit". So an agent run is not held by the "no estimate yet" rule only because `gate_cpu_target` is set, and a gate without an estimate waits until nothing else runs when only `gate_cpu_target` is set, as it would with `cpu_target`.
- "A start alone always runs" stays: a gate with nothing else running starts whatever its share.

Rejected:

- counting only gate load against the gate share (busy cores of gates only): the load average cannot be split by kind, and estimates alone ignore load from outside orch;
- giving agents a bonus over `cpu_target` (for example 100 % for agents): changes the meaning of an existing key.

### Decision 3: `gate_cpu_target` above the profile's `cpu_target` is rejected

A gate share larger than the agents' target would favour gates, the opposite of the key's purpose. `schedule.load` fails with

```
profiles.<name>.gate_cpu_target: expected an integer between 10 and <cpu_target>
```

when both are set and `gate_cpu_target > cpu_target`. Equal values are allowed (same as unset). A value outside 10–100 fails with the existing range message naming `profiles.<name>.gate_cpu_target`.

Rejected: allowing it silently (a mistaken value would reproduce the observed problem with no hint); a doctor warning only (the file check already rejects other contradictions, such as equal `from` and `to`).

### Decision 4: Visible in the waiting reason, status and doctor

- A gate refused by its share logs `cpu: busy <x> of <n> cores, need <x>, gate target <n> %`; an agent run keeps `cpu: busy <x> of <n> cores, need <x>, target <n> %`. Both stay one reason each, logged once per change (REQ-268), and appear in `pool.json` and the `Waiting` lines of `orch status` unchanged in shape.
- `schedule._label` appends `gate_cpu_target <n> %` after `cpu_target <n> %`, so `orch status` and the `machine-settings` doctor check show it.
- `doctor`'s `machine-settings` check adds `gate_cpu_target` to the reading-availability warnings with source `os.getloadavg`, as for `cpu_target`.

### Invariants

- A profile without `gate_cpu_target` admits every start exactly as before (same reasons, same order, same log lines).
- Agent admission never reads `gate_cpu_target`.
- `max_gates`, tool limits, memory and swap checks, FIFO order and "a start alone always runs" are unchanged.
- The key is a checked integer; no agent output, ticket text or journal text reaches it (the security paragraph of ADR-0046 holds).

## Implementation guidance

- `src/beads_orch/schedule.py`: add `gate_cpu_target` to the profile keys and to the `_integer` range table (10–100); after both keys of a profile are read, reject `gate_cpu_target > cpu_target` with the Decision 3 message; add `gate_cpu_target: int | None = None` to `Active`; extend `_label` as in Decision 4.
- `src/beads_orch/pool.py`: in `Admission._reason`, compute `target = limits.gate_cpu_target if need.gate and limits.gate_cpu_target is not None else limits.cpu_target`; use `target` for the early return, the "no estimate yet" rule and the CPU comparison; prefix the reason's target with `gate ` when the gate key chose it.
- `src/beads_orch/doctor.py`: include `gate_cpu_target` in the load-average availability warning.
- Tests (unit only, no fake changes): `tests/unit/test_pool.py` (`test_req355_…`: gate share, unset, only gates, alone), `tests/unit/test_schedule.py` (range, above `cpu_target`, label), `tests/unit/test_doctor_windows.py` (warning).

## Consequences

- New: one machine-settings profile key, `gate_cpu_target`, and one waiting-reason text, `cpu: busy <x> of <n> cores, need <x>, gate target <n> %`. No `orch.toml` key, state field, result-file field, journal field, hook event, kind, label, CLI command or option, environment variable, module or dependency; `pool.json` keeps its shape; `tests/fakes/` unchanged. Not BREAKING.
- **Security.** The new key is operator configuration in the machine settings file, checked like `cpu_target`. Raising or lowering it changes only when work that would run anyway starts; it grants no code execution, path or privilege. It falls under the existing threat row for parallel-dispatch limits (R-175, Accepted (band)); no new `R-` id. The admission inputs remain numbers orch measures (REQ-266, REQ-267, REQ-273).
- **Risks and trade-offs.**
  - *Gates wait longer.* With a lower share, gates start later, so merges finish later. This is the intended trade; the follow-up checks merge latency too.
  - *Gates exceed their estimate.* The estimate is the mean times 1.25 (ADR-0046); a gate at its p90 may still fill the machine after admission, and the load average then delays agents. `gate_workers` remains the tool to cap a gate's actual use.
  - *The 1-minute load average lags.* Unchanged from ADR-0046.
- **Migration:** none. A settings file without the key behaves as before. Rollback reverts the change merge; a settings file that sets `gate_cpu_target` then fails to load naming the unknown key, so remove the key before downgrading.
