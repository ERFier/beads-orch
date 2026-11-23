# Dispatch
Features: `parallel-dispatch`, `schedule-profiles`

## What it does

`orch run` starts several jobs at once: agents, gates and merges. A pool limits how many run together and lets a start wait until the host has room. Schedule profiles change those limits by time of day.

A waiting release gate goes first. While it waits for `max_gates` or the gate CPU share, no other gate (attempt, rerun, merge, pipeline command) starts; running gates and agent runs are not stopped.
After it, the gate of an expedited ticket or change (`orch expedite`, including its tree) goes before other waiting gates; the CPU and `max_gates` checks stay. The log says `gate of <id> goes first (expedited)`.

## When it acts

Every pass of `orch run`, before a job starts. A start that has to wait gives its slot back, so other work is not blocked behind it. A profile applies from the moment its window opens.

## What you see

- `orch status` shows the running jobs, the active profile and why a start waits.
- `orch queue` shows which tickets start next and, with `--all`, why others wait.
- The run journal records each admission wait.
- A gate that waits behind a waiting release gate shows `waiting for release gate`.
- A start with no estimate of its own uses an estimate of the same work or type in the repo, and the waiting line names it, for example `memory: need 625 MB (estimate from review runs of any tool), …`.
- A merge or attempt gate whose command `gate_rules` chose is keyed by a digest of all selected rule names and the complete command it runs (the attempt check included), for example `merge:rule:3f9a…`, and is estimated from past runs under that key alone; a rule whose command changed starts without history. It is admitted in one of three ways, in this order. Its own history always wins: with past runs under the key, their estimate is used and nothing else, and the gate takes no `max_gates` slot when that estimate is below 1 core and below 512 MB. Without own history, and with every selected rule declaring `light = true`, it is admitted at 256 MB and 0.5 core and takes no `max_gates` slot. Otherwise, with no own history and at least one selected rule not declared light, it is admitted like a full gate, on the full-gate estimate and a `max_gates` slot, because orch cannot tell a docs rule from one that runs a test suite. The gate CPU share and the memory checks still apply in all three cases. A full gate never borrows an estimate from rule-chosen runs. The gate's journal line records the key and the estimate it was admitted on (`admission`, `est_mem_mb`, `est_cores`, `est_source`); see [Admission of rule gates](../../extending.md#admission-of-rule-gates).
- A pipeline command step (`command:<name>`) is the exception: without past runs of its own it is admitted at a fixed 256 MB and 0.5 core, never at the gate estimate, so a short install is not held behind gate load.

## What you can decide

- `tools.*.max_parallel` limits agents per tool; `profiles.*.max_parallel`, `max_gates`, `cpu_target`, `gate_cpu_target` and `memory_reserve_mb` limit the whole run.
- `schedule.windows.*` picks a profile by weekday and time; `profiles.*.hold` holds kinds of work; `profiles.*.nice` lowers process priority.
- All keys are in [Configuration](../../reference/configuration.md). The commands `run`, `status` and `queue` are in [CLI](../../reference/cli.md).

## Details

[ADR-0046](../../adr/0046-parallel-dispatch.md), [ADR-0072](../../adr/0072-gate-cpu-share.md), [ADR-0098](../../adr/0098-pool-admission.md), [ADR-0146](../../adr/0146-release-gate-first.md) (a waiting release gate goes first), and the spec [parallel-dispatch](../../../openspec/specs/parallel-dispatch/spec.md).
