# Design

## Context

This design fits the following code facts (develop at 8ce1e075):
- `gatebackends.run_local(backend, request, ...)` runs every local gate process: attempt, rerun, merge, release and pipeline commands (`gitops.run_command`), and `probe_gate`. It creates a per-run temp dir (`make_run_temp(run_root(), "gate")`, ADR-0042), sets TMPDIR in the environment, waits for `pool.admit` when it has a stage, and runs `gitops.sh(argv, group=True, timeout=request.timeout_s, nice=...)`. The temp dir is removed afterwards, also after a timeout.
- `ShellBackend.argv` builds the script with `gitops.gate_script(setup, command, check)`. With a setup or a check, the script reports a failed block by writing `setup` or `check` into `ORCH_GATE_STATUS`. Without both it is exactly the command.
- `util.sh(..., group=True)` polls the leader every 0.1 s until the deadline and raises `subprocess.TimeoutExpired` after `_kill_tree` (SIGTERM to the group, SIGKILL after 5 s). `util._Run.sample()` is called every `SAMPLE_INTERVAL_S` (2.0 s) by the `rss-sampler` thread. `group_rss(pgid)` scans `/proc/*/stat`, selects the entries of the process group and sums `statm` resident pages. `cpu_s` comes from `wait4` after the leader ended, so a timed-out run has `cpu_s` null.
- `gitops.GateRun` is what `_run_once` and `_execute_gate.once` hand to the `report` callback that writes the journal line. Lines of non-shell backends carry `backend` and `steps` (REQ-396). Shell-only lines carry neither.
- A timed-out gate gives the finding `Acceptance gate timed out (<cmd>) after <timeout> s; last output: ...` in `gitops._execute_gate` and `gitops._stage_verdict`.
- `progress.estimate("gate", db, {"stage": stage, "outcome": "passed"})` is the median of the last ten passed gates of the repo and stage, with at least three required, else None. It is the `usually X` of the heartbeat.
- `loop.gate_debt_text` writes the fixed debt description with the newest `tests` summary of the window in a fenced JSON block (`json.dumps(..., ensure_ascii=True)`). `journal.debt_window` selects the window's lines.
- `confkeys.Key` registers a key with a trust class. Class `exec` allows the machine and workspace layers (ADR-0086); `general.gate_shell` is such a key.

The measurements in the proposal's Why come from the workspace journal `runs.jsonl` on 2026-11-03.

Security contracts touched: the security model of `docs/architecture.md` (output of a gate process is untrusted data and never becomes code or arguments), and the trust classes of keys (ADR-0086).

## Goals / Non-Goals

Goals:
- A gate of any language can report where its time goes, without orch parsing its command.
- The journal, `orch metrics` and the gate-debt ticket show per-phase durations measured by orch's clock.
- A gate whose processes stop using CPU is stopped and reported as a hang, long before `timeout_s`, with no false stop of a busy gate.

Non-goals:
- Named phase lists in `orch.toml` (Decision 1).
- Phases or hang checks for remote backends.
- Rerunning a hung gate, or a new retry policy.
- Any saving claim (proposal, Why).

## Decisions

### Decision 1: One phase file, not a phase list in `orch.toml`

Every local gate run gets `ORCH_GATE_PHASES`, the path of an empty regular file created by orch in the run's temp dir (outside the worktree, removed with it). The gate appends lines:
- `begin <name>`: phase `<name>` starts now and the open phase, if any, ends now with `rc` null.
- `end <name> <rc>`: the open phase `<name>` ends now with exit status `<rc>`.

The variable is offered to every stage, reruns included, and to non-shell local backends, which may write the same lines. A shell gate opts in with a small helper, for example `p() { [ -z "$ORCH_GATE_PHASES" ] || printf 'begin %s\n' "$1" >> "$ORCH_GATE_PHASES"; }; p ruff && ruff check . && p mypy && mypy && p pytest && pytest`. The guard keeps such a command working where orch sets no file, as `${ORCH_GATE_REPORT:+...}` does today.

Rejected:
- Option (a) of the candidate, an ordered list of `{name, command}` beside the plain string in the three command keys. It changes the type of keys that `gate_rules`, `orch config show`, `orch doctor`, reuse fingerprints and the gate-command field all read, and every repo would have to restate its gate to get any data. The file gives the same data for a plain string and costs nothing for a gate that writes nothing.
- Splitting the command on `&&`. The candidate rules it out: it is shell-specific and wrong for scripts, Makefiles and test runners.
- Times written by the gate. They would be untrusted and need a clock check. orch's own stamp needs none (Decision 2).

### Decision 2: orch stamps each line with its own clock when it reads it

The `sh` poll loop calls a `watch` callback about once per second: on the first wake-up at least 1 s after the last call (it already wakes every 0.1 s). The phase reader reads the new bytes since its last offset and stamps every complete new line with `journal.now()` and `time.monotonic()`. After the leader ended, a last read stamps the rest with the gate's end. Lines read in one call get the same stamp. A phase's time is therefore exact to about one second, which is enough for phases of tens of seconds and more.

Rejected:
- Reading in the `rss-sampler` thread. Its 2 s interval halves the resolution, and that thread serves every registered group, agents included.
- `inotify`. Not in the standard library (ADR-0004), and not portable.

### Decision 3: Phases are untrusted, bounded data

The gate process runs agent-written code, so the file is untrusted (security model). The parser:
- opens the file with `O_NONBLOCK` and `O_NOFOLLOW` and checks `S_ISREG` with `fstat`, like the status file; anything else means no phases;
- reads at most 64 KiB in total; the rest is ignored;
- accepts only `begin <name>` and `end <name> <rc>`, with `<name>` matching `[A-Za-z0-9_.:/-]{1,80}` and `<rc>` an integer from 0 to 255, separated by single spaces;
- drops an `end` whose name is not the open phase;
- keeps the first 50 phases;
- logs `gate phases: dropped N lines` once per run when it dropped anything.

Phase data never changes the gate's outcome, its reuse fingerprint (ADR-0013) or its recorded command, because it reaches the gate only through the environment.

Rejected:
- Free-form names. They would reach the metrics table and the debt ticket; the pattern keeps them one-line and shell-inert.
- Failing the gate on a malformed file. A measurement must never change a gate result.

### Decision 4: orch marks its own setup and check blocks

When the script has a setup or a check block, `gate_script` adds `begin setup` / `end setup $?` and `begin check` / `end check $?` around them, written with `printf` into `"$ORCH_GATE_PHASES"` and only when the variable is set. The command's own lines follow. Without a setup and a check, the script is still exactly the command (acceptance-gate, "Gate setup runs before every gate command"). Time not covered by any phase is shown as `(unmarked)` (Decision 6).

Rejected:
- A `begin command` marker before the command. It would hide the command's own first phase behind an orch-named one and make the `(unmarked)` row meaningless.

### Decision 5: The journal field `phases`

A gate line gets `phases` only when at least one phase was read: a list in `begin` order of `{"name", "start", "end", "duration_s", "rc"}`, with `start` and `end` in the journal's time form, `duration_s` rounded to 0.1 and `rc` an integer or null. A phase still open when the gate ends gets the gate's end and, when the leader exited, its exit status; after a timeout or a hang, `rc` null. A reused gate has no `phases`.

Rejected:
- Reusing `steps` (REQ-396) for shell lines. REQ-396 says shell-only lines keep their fields, and `steps` has no start, end or exit status.

### Decision 6: Metrics and gate debt read the phases

`orch metrics` gets the table "gate phases": per repo, stage, scope and phase name, the number of gates with that phase, the median and the total `duration_s`, sorted by total. Per gate, `(unmarked)` is `duration_s` minus the sum of its phase durations, never below 0. Only gates with `phases` count, and `--since` applies. `--csv` writes `metrics-phases.csv` with the columns `repo`, `stage`, `scope`, `phase`, `gates`, `median_s` and `total_s`.

The gate-debt description, when at least one gate of the window carries `phases`, adds the key `phases` to its JSON data block: per phase name, the number of window gates with it and its median, plus `(unmarked)`. The block is written as today with `json.dumps(..., ensure_ascii=True)` inside the fence. The fixed text gains one sentence: the phase medians show how much of the gate the tests take. The pruning rules and the role stay.

Rejected:
- A new `orch metrics --phases` option. One more table in the existing output needs no option.
- Filing debt tickets per phase. That is a new rule beyond the candidate.

### Decision 7: A hang is "no CPU for a stretch after a multiple of the estimate"

`[general] gate_hang_idle_s` is an integer, 0 (check off) or 60 to 86 400, default 600. `[general] gate_hang_factor` is a number from 1 to 100, default 2. Both are class `exec`, so a machine layer can set them for a slow host. Any other value is a configuration error naming the key: exit 2 at start, and a reload keeps the previous configuration.

The watch (Decision 2) also reads the group's CPU time at every call: the sum of `utime + stime + cutime + cstime` of the live processes of the group, from the same `/proc/<pid>/stat` scan as `group_rss`, in clock ticks converted with `SC_CLK_TCK`. The growth between two reads is the sum of the positive per-process differences, plus the whole CPU time of a process that appeared since the last read. A process that left adds nothing, so a drop is never negative growth. A gate is hung when both hold:
- it has run (after admission) longer than `gate_hang_factor` times its estimate, or there is no estimate;
- its CPU time grew by less than 1 % of one CPU (`0.01 * gate_hang_idle_s` CPU seconds) over the last `gate_hang_idle_s`.

The threshold of 1 % is a constant, not a key. With the default it allows 6 CPU seconds in 10 minutes, far below any test run, and above the wake-ups of idle interpreters.

Without readings (no `/proc`, or the scan fails) the check is off for the run, and `timeout_s` applies as before.

Rejected:
- The time multiple alone. Measured ratios reach 541 for attempt gates, because the estimate mixes docs gates and test gates (proposal, Why).
- Load or process-state checks (`D` state, no children). The hung xdist workers slept in a futex wait (`S` state), like an idle worker of a busy gate between tests.
- A CPU threshold key. A third knob nobody can tune without data; `idle_max_s` gives the data first (Decision 8).
- No check without an estimate. A new workspace would keep waiting for `timeout_s`, and 10 minutes without CPU is a hang for any gate.

### Decision 8: A hang is a timeout with a reason

When the watch finds a hang, `sh` ends the group with `_kill_tree` and raises `GateHung`, a subclass of `subprocess.TimeoutExpired` with `idle_s` and `after_s`. Every caller that handles a timeout handles it unchanged, so the run's outcome is `timeout` and older readers of the journal keep working. The gate line adds `hang: {"idle_s": N, "after_s": M}`. The log line says `<subject>: <stage> gate hung: no CPU for N s after M s (usually X)`, and the finding says `Acceptance gate hung (<cmd>): no CPU for N s after M s (usually X); last output: ...`. The gate kind stays `code`, as for a timeout, so attempts and escalation count as before.

Every local gate line with readings gets `idle_max_s`, the longest stretch, in whole seconds, in which the CPU growth stayed below the threshold rate. It is the data for tuning the default after the release.

Rejected:
- A new outcome `hung`. Every reader of `outcome` (metrics, estimates, gate debt, `orch logs`) would need a change, and the candidate asks to keep the outcome compatible.
- Classifying a hang as `env`. A deadlock is usually in the code under test; the agent must see it.

### Decision 9: No Feature registration

The phase file costs a gate that writes nothing one empty file, and the hang check is on by default. No function stays off without a key, so no `hooks.Feature` is registered (openspec config, design rule).

## Invariants

- **No push, tag or branch move.** Nothing here touches git.
- **Merges only through `merge_into`.** Unchanged; a hung merge gate fails like a timed-out one.
- **Hooks never stop the loop.** No hook event is added.
- **Processes.** orch ends only the gate's own process group, with the same `_kill_tree` as a timeout. No `shell=True`; the markers of Decision 4 go into the existing gate script, and the command is still one argument of the gate shell.
- **Untrusted data.** The phase file is parsed with fixed patterns and bounds (Decision 3). Names reach the journal, metrics and the debt ticket only as validated text, and the ticket only inside the escaped JSON block.

## Risks / Trade-offs

R-206: a healthy but quiet gate is stopped as hung, or forged phase lines mislead metrics and the gate-debt ticket.
- A gate that waits for a remote service or sleeps for 10 minutes is stopped. Mitigation: the time multiple, `gate_hang_idle_s` per machine or workspace, 0 to turn the check off, the reason in the log and the finding, and `idle_max_s` to tune the default from data.
- A gate process writes phase lines that hide where its time goes. Mitigation: orch's own clock, the bounds, and the `(unmarked)` remainder computed from orch's `duration_s`; phases never change a result.
- The `/proc` scan per watch call adds CPU to orch. Mitigation: once per second per running gate, the same scan `group_rss` does every 2 s today.

## Migration Plan

- No migration. Both keys default as stated; a workspace that wants the old behaviour sets `gate_hang_idle_s = 0`.
- Lines without `phases`, `hang` or `idle_max_s` read as before.
- This repo's `test_command` gets phase markers after the release (Workflow follow-up).

## Open Questions

None.
