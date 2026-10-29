# Proposal

## Why

- **Agent runs wait behind gates.** Observed on 2026-10-29 on the 6-core VM, from the journal (`cpu_s / duration_s`): agent runs use few cores (work runs median 0.17, p90 0.60; review 0.05), gates many (integration median 2.42, p90 3.66; full 2.26; attempt 0.96, p90 2.56). CPU admission (ADR-0046, `cpu_target` 90 %) counts the 1-minute load average, which a gate's pytest workers push to 5–6.7 of 6 cores. That day the log had 94 lines `agent run waits: cpu: busy 6.4 of 6 cores, need 0.4, target 90 %` for 5 tickets, and 127 gate CPU waits. With `max_gates = 2` (set 2026-10-29 20:50) and more tickets in parallel, gates can keep the machine busy all day and agents stop starting.
- **Agents are the work, gates the check.** An agent that needs 0.2 cores should not wait for a gate's six workers.
- **The existing knobs do not separate them.** `gate_workers` slows every gate; `nice` applies to agents and gates alike; `cpu_target` treats both the same.
- **The saving is a hypothesis until measured.** The counts above are one day's observation. This change claims no fewer waits and no shorter runs in its requirements: they describe which CPU target a start is checked against. A profile without the new key keeps its admission exactly. The Workflow follow-up counts the agent CPU waits per day before and after a machine sets the key.

This change takes the candidate `beads-orch-v7n6`.

Candidates: beads-orch-v7n6

## What Changes

- **A CPU share for gates** (optional profile key in the machine settings file, ADR-0045): `gate_cpu_target`, an integer percentage 10–100.
  - A gate start (every gate that enters admission: attempt, rerun, merge, release, pipeline `command:` steps) is admitted by the CPU check only while busy cores plus its estimate stay within `gate_cpu_target` % of the cores.
  - An agent run keeps `cpu_target`.
  - Unset, a gate uses `cpu_target`, as today.
  - Set without `cpu_target`, only gates have a CPU check.
  - The busy cores, the estimate, "a start alone always runs" and "a start without an estimate waits until nothing else runs" are unchanged.
- **Checked like the other limits:** outside 10–100, or above the same profile's `cpu_target`, loading fails naming `profiles.<name>.gate_cpu_target`.
- **Visible:** a waiting gate logs `cpu: busy <x> of <n> cores, need <x>, gate target <n> %`. The profile limits in `orch status` and `machine-settings` show `gate_cpu_target <n> %`. `orch doctor` warns when a profile sets it without a load average, as for `cpu_target`.

Not BREAKING. No `orch.toml` key.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `parallel-dispatch`: ADDED "Gates have their own CPU share" (REQ-355). MODIFIED "Admission control keeps the machine inside its limits" (REQ-267): the CPU check of a gate uses the gate's target.
- `office-hours`: MODIFIED "The settings file is checked" (REQ-256) and "Status and doctor show the schedule" (REQ-262) for the new key.

## Impact

- **Code:** `src/beads_orch/schedule.py` (profile key, check, label, `Active` field), `src/beads_orch/pool.py` (`Admission._reason`), `src/beads_orch/doctor.py` (reading warning).
- **Tests:** `tests/unit/test_pool.py`, `tests/unit/test_schedule.py`, `tests/unit/test_doctor_windows.py` (unit only; no fake changes).
- **Docs:** `docs/extending.md` (machine settings, parallel runs), `docs/architecture.md` (admission, security paragraph of ADR-0046), new `docs/adr/0072-gate-cpu-share.md`, `docs/decisions.md`, `docs/security/security-requirements.md` (index line REQ-355), `docs/security/threat-model.md` (mapping), changelog fragment.
- **Interfaces:** one new profile key `gate_cpu_target` in the machine settings file. No `orch.toml` key, state field, result-file field, journal field, hook event, kind, label, CLI command or option, environment variable, module or dependency. `pool.json` keeps its shape (only the reason text is new).
- **Migration:** none. A settings file without the key behaves as before. Rollback reverts the change merge; a settings file that sets the key then fails to load with an unknown-key message naming it, so remove the key before a downgrade.
