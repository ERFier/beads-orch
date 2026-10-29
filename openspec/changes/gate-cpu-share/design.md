# Design

## Context

ADR-0046 admits every agent run and every gate of a stage through `pool.Admission.admit`. When another start runs and the active profile sets `cpu_target`, `Admission._reason` computes

```
busy = max(load1, sum of the running starts' core estimates)
refuse if busy + need.cores > cpus * cpu_target / 100
```

for agents and gates alike. `need.gate` already tells the two apart (it drives `max_gates`). The profile comes from the machine settings file (ADR-0045, `schedule.load`), whose integer keys are checked by `schedule._integer` with a range table; `schedule.Active` carries the active profile's limits; `schedule._label` lists them for `orch status` and the `machine-settings` doctor check; `doctor` warns when `cpu_target` is set but `os.getloadavg` is missing.

The observation in the proposal: a gate's workers fill the load average, and agent runs needing 0.2–0.6 cores then wait for minutes. The same check can keep room for agents if gates are admitted against a lower share than agents.

## Goals and non-goals

- Goal: let a machine reserve CPU headroom for agent runs by admitting gates against a lower target.
- Goal: no change for a profile without the new key.
- Non-goal: changing how busy cores are measured (load average vs. estimates), the estimate, or the count limits.
- Non-goal: throttling a running gate. A gate admitted under its share may still grow beyond its estimate; the load average then also delays agents. The follow-up measures whether the share is enough in practice.
- Non-goal: a share for agents, per-stage gate shares, or per-repo shares.

## Decisions

### Decision 1: One profile key `gate_cpu_target`, a percentage like `cpu_target`

The key sits in a profile next to `cpu_target`, an integer 10–100, checked by `schedule._integer` with the same range. It is a machine setting, not `orch.toml`, because CPU capacity belongs to the machine (ADR-0045) and windows may want a different share at night.

Rejected:
- a share in cores (`gate_cores = 4`): `cpu_target` is a percentage; two units for one check confuse;
- a share as a fraction of `cpu_target` (`gate_cpu_share = 0.7`): one more indirection to compute the effective limit;
- an `orch.toml` key: the limit is the machine's, and several workspaces may share one machine;
- lowering `cpu_target` for agents only (reversing the roles): the ticket asks gates to yield, and the existing key keeps its meaning for agents.

### Decision 2: A gate's CPU check uses `gate_cpu_target`; an agent's uses `cpu_target`

In `Admission._reason` the CPU target of a start is `limits.gate_cpu_target` when `need.gate` and the key is set, else `limits.cpu_target`. Busy cores and the comparison stay as they are. The check runs when that target is set and the load average is readable.

- Unset `gate_cpu_target`: gates use `cpu_target`, the behaviour before this change (default = `cpu_target`, as the candidate asks).
- `gate_cpu_target` without `cpu_target`: gates have a CPU check, agents none. This follows from "each key limits its kind of start" and needs no special case.
- The early return "neither `memory_reserve_mb` nor `cpu_target` set → admit" becomes "no memory reserve and no CPU target **for this start** → admit". So an agent run is not held by the "no estimate yet" rule only because `gate_cpu_target` is set, and a gate without an estimate waits until nothing else runs when only `gate_cpu_target` is set, as it would with `cpu_target`.
- "A start alone always runs" stays: a gate with nothing else running starts whatever its share.

Rejected:
- counting only gate load against the gate share (busy cores of gates only): the load average cannot be split by kind, and estimates alone ignore load from outside orch;
- giving agents a bonus over `cpu_target` (for example 100 % for agents): changes the meaning of an existing key.

### Decision 3: `gate_cpu_target` above the profile's `cpu_target` is rejected

A gate share larger than the agents' target would favour gates, the opposite of the key's purpose. `schedule.load` fails with `profiles.<name>.gate_cpu_target: expected an integer between 10 and <cpu_target>` when both are set and `gate_cpu_target > cpu_target`. Equal values are allowed (same as unset).

Rejected: allowing it silently (a mistaken value would reproduce the observed problem with no hint); a doctor warning only (the file check already rejects other contradictions, such as equal `from` and `to`).

### Decision 4: Visible in the waiting reason, status and doctor

- A gate refused by its share logs `cpu: busy <x> of <n> cores, need <x>, gate target <n> %`; an agent run keeps `… target <n> %`. Both stay one reason each, logged once per change (REQ-268), and appear in `pool.json` and the `Waiting` lines of `orch status` unchanged in shape.
- `schedule._label` appends `gate_cpu_target <n> %` after `cpu_target <n> %`.
- `doctor`'s `machine-settings` adds `gate_cpu_target` to the reading-availability warnings with source `os.getloadavg`.

## Invariants

- A profile without `gate_cpu_target` admits every start exactly as before (same reasons, same order, same log lines).
- Agent admission never reads `gate_cpu_target`.
- `max_gates`, tool limits, memory and swap checks, FIFO order and "a start alone always runs" are unchanged.
- The key is a checked integer; no agent output, ticket text or journal text reaches it (the security paragraph of ADR-0046 holds).

## Security

The new key is operator configuration in the machine settings file, checked like `cpu_target`. Raising or lowering it changes only when work that would run anyway starts; it grants no code execution, path or privilege. It falls under the existing threat row for parallel-dispatch limits (R-175, Accepted (band)); no new `R-` id. The admission inputs remain numbers orch measures (REQ-266, REQ-267, REQ-273).

## Risks and trade-offs

- **Gates wait longer.** With a lower share, gates start later, so merges finish later. This is the intended trade; the follow-up checks merge latency too.
- **Gates exceed their estimate.** The estimate is the mean times 1.25; a gate at its p90 may still fill the machine after admission, and the load average then delays agents. `gate_workers` remains the tool to cap a gate's actual use.
- **The 1-minute load average lags.** Unchanged from ADR-0046.

## Migration

None. Rollback reverts the change merge; a settings file that sets `gate_cpu_target` then fails to load naming the unknown key, so remove it before downgrading.
