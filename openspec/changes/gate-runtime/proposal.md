# Proposal

## Why

- **Two hung gates held a gate slot and a job slot for two hours.** On 2026-11-01 both attempt gates of `beads-orch-78uk.1` (started 16:31 and 17:49 UTC) hung. After 55 minutes all four pytest xdist workers were at 0 % CPU, with the main thread in a futex wait, no child processes and a load of about 0.6. The usual attempt gate took 4m47s. Each ran until `timeout_s` 3600: the journal has outcome `timeout`, `duration_s` 3603.7 and 3603.8, and `cpu_s` null. Only the heartbeat lines `still running after N (usually X)` showed the hang. The agent got a plain "timed out" finding.
- **Timeouts are rare, and both were hangs.** Measured on 2026-11-03 over the workspace journal (`runs.jsonl`): beads-orch has 2 186 non-reused gate lines (1 044 attempt, 912 merge, 216 rerun, 14 release). Exactly 2 have outcome `timeout`, the two hangs above, together 7 207 s.
- **"A multiple of the usual duration" alone cannot tell a hang.** Over the same lines, each gate's duration divided by the median of the 10 earlier passed gates of its repo and stage (the estimate behind `usually X`) has a median of 1.00 for every stage. The maximum is 541 for attempt gates (the estimate mixes 0.6 s docs gates with 5-minute test gates), 16.5 for merge and 2.0 for release gates. So the time multiple only gates the check. The signal is the CPU use of the gate's process group, which orch already reads from `/proc` every 2 s for `peak_rss_mb`.
- **The journal cannot say where a gate's time goes.** A gate line has one `duration_s`, plus per-test data when the gate writes JUnit XML into `$ORCH_GATE_REPORT`. The candidate reports for 2026-11-02 a merge gate of about 1 000 s against about 415 s of pytest test time over 4 workers (`orch metrics --tests`). Measured on 2026-11-03: the 203 passed full merge gates of beads-orch since 2026-10-27 have a median of 755 s. The rest (ruff, mypy, the xdist and serial passes, the Sphinx docs build, waiting for CPU) has no data, so gate-debt tickets such as `beads-orch-zci3` can only target tests.
- **No saving is claimed.** Stopping a hung gate ends a run that would otherwise end at `timeout_s`. How often that happens, and whether healthy gates have long quiet stretches, is measured after the release with the journal field `idle_max_s` this change adds (Workflow follow-up). Phase timing is measurement only.

Candidates: beads-orch-d8nf, beads-orch-rfiv

This change takes the candidates `beads-orch-d8nf` (gate phase timing) and `beads-orch-rfiv` (a hung gate runs until `timeout_s`).

## What Changes

- **Phase file (REQ-533).** Every local gate run gets `ORCH_GATE_PHASES`, the path of an empty file in the run's own temp dir. A gate command, in any language, may append the lines `begin <name>` and `end <name> <rc>`. orch reads the file at least once per second while the gate runs and once after it ends. It stamps each new line with its own clock, so the gate never supplies a time. orch never parses the command string. When the repo sets `gate_setup` or an `attempt_check_command`, orch's own gate script writes the phases `setup` and `check`.
- **Phase lines are untrusted and bounded (REQ-534).** orch reads at most 64 KiB and keeps at most 50 phases. It accepts only the two line forms, with names of `[A-Za-z0-9_.:/-]{1,80}` and an `rc` from 0 to 255. It drops every other line and logs the count once. A missing, unreadable or non-regular file means no phases. Phase data never changes a gate's result, its reuse fingerprint or its recorded command.
- **Gate lines record phases (REQ-535).** A gate journal line gets `phases`: a list of `{name, start, end, duration_s, rc}` in the order of their `begin`. An open phase ends at the next `begin` (with `rc` null) or at the end of the gate (with the gate's exit status). The field appears only when at least one phase was read.
- **`orch metrics` shows phase times (REQ-536).** A new table lists, per repo, stage, scope and phase name, the number of gates, the median and the total duration. A row `(unmarked)` covers the gate time outside every phase. `--csv` writes `metrics-phases.csv`. The table is left out when no gate in the window has phases.
- **The gate-debt ticket carries the phase medians (REQ-537).** When gates of the debt window carry phases, the fixed description adds their median per phase and `(unmarked)` inside the existing fenced JSON data block, written with escaping.
- **Hang thresholds (REQ-538).** `[general] gate_hang_idle_s` (0 turns the check off, otherwise 60 to 86 400, default 600) and `[general] gate_hang_factor` (a number from 1 to 100, default 2), both class `exec` (machine layer or `orch.toml`).
- **orch stops a hung gate (REQ-539).** A local gate is hung when it has run longer than `gate_hang_factor` times its estimate (without an estimate, no time multiple applies), and the CPU time of its process group, read from `/proc`, grew by less than 1 % of one CPU over the last `gate_hang_idle_s`. orch then ends the process group as on a timeout. Without `/proc` readings the check is off, and `timeout_s` applies as before.
- **A hang is reported as a hang (REQ-540).** The journal line keeps outcome `timeout`, so older readers keep working. It adds `hang` with `idle_s` and `after_s`. Every local gate line records `idle_max_s`, its longest stretch below the CPU threshold. The log line and the finding the agent gets say `gate hung: no CPU for N s after M s (usually X)` instead of "timed out".
- **Docs.** ADR-0108; `docs/architecture.md` (gate section: the phase file, the hang check); `docs/extending.md` (writing phase markers from a gate in Python, Go and TypeScript projects); `docs/reference/configuration.md` (generated); the `orch.toml` templates; the security docs (REQ-533 to REQ-540, R-206); `added` and `changed` fragments.

New: the `orch.toml` keys `[general] gate_hang_idle_s` and `[general] gate_hang_factor`; the gate environment variable `ORCH_GATE_PHASES`; the journal fields `phases`, `hang` and `idle_max_s` of gate lines; the `orch metrics` table "gate phases" and its CSV file `metrics-phases.csv`. No new state field, hook event, Beads label, result-file field, CLI command, CLI option or dependency.

Not breaking: both keys are optional with defaults. The phase file only adds an environment variable and a file outside the worktree. A gate that writes no phase lines runs and is recorded as before. A hung gate's line keeps outcome `timeout`. The one visible change of behaviour: a gate that is quiet for `gate_hang_idle_s` after its time multiple now stops before `timeout_s`. Setting `gate_hang_idle_s = 0` restores the old behaviour.

Out of scope:
- A list of named phases in `test_command`, `integration_test_command` or `attempt_test_command` (the candidate's option (a)). The phase file gives the same data with the plain string, and the keys keep their type (design Decision 1).
- Splitting or parsing the gate command string.
- Phases and hang checks for remote gate backends. Their results keep `steps` (REQ-396), and orch has no process to watch.
- Rerunning a hung gate. A hang is handled like a timeout, and the rerun rules for failed gates stay unchanged.
- Naming the current phase in the heartbeat lines.
- Changing the gate-debt role or its pruning rules. The phase medians are data for the ticket and for a human, not a new rule.
- Writing phase markers into this repo's `test_command`. That uses what the change adds and is a Workflow follow-up.

## Capabilities

### New Capabilities

- `gate-phases`:
  - Every local gate run gets a phase file, and orch stamps its lines (REQ-533).
  - Phase lines are untrusted, bounded data (REQ-534).
- `gate-hang`:
  - The hang thresholds are configured (REQ-538).
  - orch stops a gate whose process group stays without CPU (REQ-539).
  - A hang is reported as a hang (REQ-540).

### Modified Capabilities

- `run-journal`: new requirement "Gate lines record their phases" (REQ-535).
- `run-metrics`: new requirement "orch metrics reports gate phases" (REQ-536).
- `gate-debt`: new requirement "The debt ticket carries the phase medians" (REQ-537).

## Impact

- **Code:**
  - `gatephases.py` (new, stdlib only): the line parser with its bounds, the reader that stamps new lines with orch's clock, and the phase list of a run.
  - `util.py`: `group_rss` also sums the group's CPU ticks in the same `/proc` scan, `_Run` keeps the CPU samples, and `sh(..., group=True)` takes an optional `watch` callback that may stop the run with a `GateHung` subclass of `TimeoutExpired`.
  - `gatebackends.py` and `gitops.py`: `run_local` creates the phase file, passes the watch, and hands `phases`, `hang` and `idle_max_s` to `GateRun`. `gate_script` writes the `setup` and `check` markers. The timeout finding names a hang.
  - `journal.py`: the three fields, and the phase rows for metrics and the debt window.
  - `cli.py`: the metrics table and its CSV file.
  - `loop.py`: the phase medians in `gate_debt_text`.
  - `confkeys.py` and `config.py`: the two keys with their ranges.
- **Tests:**
  - `tests/unit`: the parser and its bounds, the stamping with a fake clock, the phase list rules, the CPU sum over a fake `/proc`, the hang decision with fake samples, the keys, the journal fields, the metrics table and the debt text.
  - `tests/integration`: a real gate process through the gate shell that writes phase lines; a real `sleep` process run through `util.sh` with a hang watch built directly with a 1 s stretch (below the configurable range), stopped as hung.
  - `tests/e2e`: none. No loop behaviour needs a program driven end to end that a lower tier cannot show.
- **Invariants:** no push, tag, branch move or merge is added. orch ends only the gate's own process group, as on a timeout. No hook event is added, so "hooks never stop the loop" is untouched. The phase file is untrusted data: it never becomes a command, an argument or a result. No `shell=True`; the markers of `setup` and `check` go into the existing gate script.
