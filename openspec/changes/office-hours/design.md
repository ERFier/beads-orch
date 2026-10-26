# Design

## Context

- **Loop pass.** `loop.run` starts each pass with `C.reload_if_changed()` (mtime of `orch.toml`), then expires pauses, computes the dispatch hold of `orch pause --all` (`state.dispatch_pause`, logged once through `_DISPATCH_HELD`), runs the merge pass `_merge_pending_ready`, the gate-debt check, `_summarize_waiting(held=...)`, `pipeline.tick`, and finally `next_ticket(..., held=...)`. orch dispatches one ticket at a time.
- **Dispatch hold (ADR-0030).** `orch pause --all` holds every ticket start and every agent run of the loop, the approval summary included. The merge pass, the gate-debt check and pipeline steps that run no agent continue.
- **Pipeline (ADR-0026).** `pipeline.tick` runs at most one step per repo and pass; `_tick_repo` returns early when the entry is `paused`, `done` or `held`. The `release` step runs the release gate and moves the release branch.
- **Processes.** Every agent and gate runs through `util.sh(..., group=True)`, which starts the child in its own session on POSIX (`own_group`) and drains its output in threads. `_gate_once` builds the gate environment (`temp_env`, `ORCH_GATE_STATUS`); the reuse fingerprint is `[*gate_shell, setup, command]` and does not cover the environment (ADR-0042 relies on that).
- **Time zones.** `strategies.parse_reset` already uses `zoneinfo`. On Windows without the `tzdata` package `ZoneInfo` fails for every zone (docs/extending.md).
- **Configuration.** `orch.toml` lives in the git-tracked system repo and is shared by every host of a workspace. orch reads no per-user or per-machine file today; the lock records `socket.gethostname()` for diagnosis only.
- **Candidates around it.** `beads-orch-dxl` (parallel dispatch) wants `max_parallel`, a memory reserve and a CPU target that depend on the time of day. `beads-orch-qdz1` (notification routing) wants per-window notification settings. Both are separate changes.

## Goals / Non-Goals

**Goals:**
- A machine-local schedule selects one resource profile at a time, switched at the next loop pass without a restart.
- A profile can hold kinds of work, limit gate workers and lower the priority of agents and gates.
- `orch status` and `orch doctor` show the active window, the profile and the next switch.
- Without the settings file, orch behaves exactly as today.

**Non-Goals:**
- Parallel dispatch and its limits (`beads-orch-dxl`), notification routing (`beads-orch-qdz1`).
- Stopping or slowing work that already runs when a window starts.
- A per-repo schedule, a schedule in `orch.toml`, a day override command.

## Decisions

### 1. The schedule lives in a machine-local file, not in `orch.toml`

orch reads one optional TOML file:
1. `$ORCH_MACHINE_CONFIG` when it is set and non-empty;
2. else on Windows `%APPDATA%\orch\machine.toml`;
3. else `$XDG_CONFIG_HOME/orch/machine.toml`, with `~/.config` when `XDG_CONFIG_HOME` is unset or empty.

A missing file means "no schedule": no window, no profile, today's behaviour. A path that exists but is not a readable regular file is an error like a bad key. The file is per machine and per user, so a workspace that moves to another host (`beads-orch-vws`, `beads-orch-4bz`) picks up that host's schedule. Every workspace orch runs on the machine shares it, which matches "the machine is shared with the user".

Rejected:
- `[schedule]` in `orch.toml`. That file is shared by every host of the workspace (user note of 2026-10-26).
- `[hosts.<hostname>]` in `orch.toml`. Devcontainer host names change with every rebuild, and the user's working hours would be committed to a shared repo.
- A file in the workspace's data directory (`.orchestra/`). It is per workspace, not per machine, and is lost when the workspace moves.

### 2. Windows, profiles and one active window

```toml
[schedule]
timezone = "Europe/Berlin"     # optional IANA name; default: the system's local zone
default_profile = "off"        # optional; outside every window

[schedule.windows.office]
days = ["mon", "tue", "wed", "thu", "fri"]
from = "08:00"
to = "18:00"
profile = "office"             # optional; default: the window's name
skip_dates = ["2026-12-24"]    # optional; ISO dates on which the window does not start

[profiles.office]
hold = ["merges", "pipeline"]
gate_workers = 2
nice = 10

[profiles.off]                 # empty: no limits
```

- Window names and profile names match `[a-z0-9][a-z0-9_-]{0,39}`. A window's `profile` and `default_profile` must name a defined profile.
- `days` is a non-empty list of `mon`…`sun` without repeats. `from` and `to` are `HH:MM` (00:00–23:59; `to` may also be `24:00`) and differ. When `to` is earlier than `from`, the window crosses midnight and belongs to the day it starts on: `days = ["fri"]`, `from = "22:00"`, `to = "06:00"` covers Friday 22:00 to Saturday 06:00. `skip_dates` names start days.
- Times are wall-clock times in the schedule's zone. An instant is inside a window when its local date (or the previous date, for a window crossing midnight) is a listed weekday not in `skip_dates`, and its local time lies in `[from, to)`.
- When windows overlap, the first window in file order that contains the instant is active. Outside every window the active profile is `default_profile`; without it, no profile is active.
- Unknown keys in `[schedule]`, a window or a profile are rejected, so a typo never silently means "no limit".

Rejected:
- Rejecting overlapping windows at load. Overlap across midnight and weekdays is easy to get wrong, and "first match wins" is predictable and documented.
- Cron syntax. It is harder to read and to validate without a dependency, and it describes instants, not intervals.
- A holiday calendar by country. That needs data orch does not ship; `skip_dates` covers the user's days off.

### 3. Profile keys: `hold`, `gate_workers`, `nice`; `dxl` adds its own

- `hold`: a list of distinct work kinds from `tickets`, `merges` and `pipeline` (Decision 5). Default empty.
- `gate_workers`: an integer ≥ 1 (Decision 6). Default: not set.
- `nice`: an integer 0–19 (Decision 7). Default: not set (0, today's priority).

A profile without keys is valid and means "no limits". Parallel dispatch (`beads-orch-dxl`) adds `max_parallel`, a memory reserve and a CPU target as profile keys in its own change; until then they are unknown keys and rejected.

Rejected:
- Accepting `max_parallel` and the other `dxl` limits now. They would be configuration without an effect, and their meaning belongs to the admission control `dxl` designs.
- Notification settings per profile. `beads-orch-qdz1` reads the active window from `schedule.active()` and owns its settings.
- A negative `nice`. Raising the priority needs privileges and is not what the candidate asks for.

### 4. Switches apply at the next loop pass; running work finishes

At the start of every pass, right after `C.reload_if_changed()`, the loop calls `schedule.reload_if_changed()` (mtime and size of the file, or its absence) and `schedule.active(now)`, which returns the active window (or none), the profile (or none), the next switch instant (or none within 8 days) and the window after it. The loop applies the profile to every hold check, gate and agent start of that pass. When the window name or the profile name differs from the previous pass, orch logs one line, for example `schedule: office (profile office) until Mon 18:00` or `schedule: no window (profile off) until Tue 08:00`, and the first pass after startup logs it too. Work that started before the switch finishes with the profile it started with.

Errors:
- At startup of `orch run`, an invalid file prints `orch run: <file>: <key>: <problem>` and exits 2, like a `ConfigError` of `orch.toml`.
- On a reload, orch logs `schedule reload failed: <file>: <key>: <problem>` once per file version and keeps the last valid settings. A file removed while orch runs means "no schedule".

Rejected:
- Interrupting or re-nicing running work at a switch. A gate killed at 08:00 loses its run and is retried at full cost; the candidate recommends letting it finish.
- A timer thread for the switch. The loop is serial; the next pass comes within `poll_s` when idle, or after the running ticket.
- Re-reading the file on every pass without the mtime check. The check keeps a pass free of TOML parsing when nothing changed.

### 5. `hold` uses the existing hold points

- `tickets`: the same scope as `orch pause --all`. `next_ticket` and `_summarize_waiting` get `held=True` when either the dispatch pause or the profile holds tickets.
- `merges`: `_merge_pending_ready` is skipped for the pass, the approved merges of ADR-0030 included. Approvals stay stored and are merged at the first pass without the hold. `orch status` shows "merges held by schedule".
- `pipeline`: `pipeline.tick` starts no step in any repo. A step that already runs finishes. Pipeline entries keep their state; no hold ticket is made and no state field is written.

Each hold is logged once when it starts and once when it ends, next to the switch line (for example `schedule: holding merges, pipeline`). The gate-debt check, the expedite pruning, the notification of human tasks and `orch` commands outside the loop are never held. `orch pause --all` and the schedule combine: a kind is held when either holds it.

Rejected:
- A `release` kind for the release step only. The steps after `release` (install, restart) only make sense right after it, and a separate kind for each step grows with the pipeline. `pipeline` holds them together.
- Writing the hold into `state.json` like `dispatch_pause`. The schedule is computed from the file and the clock at every pass; a stored copy could only go stale.
- Holding the gate-debt check. It reads the journal and files at most one ticket; it starts no gate.

### 6. `gate_workers` reaches gates as `ORCH_GATE_WORKERS`

When the active profile sets `gate_workers`, orch adds `ORCH_GATE_WORKERS=<n>` to the environment of every gate it starts: attempt gates, `gate_rerun`, merge gates, release gates and pipeline `command:` steps that run through the gate shell. orch does not rewrite the command text. A repo opts in by reading the variable, for example `pytest -n "${ORCH_GATE_WORKERS:-auto}"`. Without the key the variable is absent, so `${ORCH_GATE_WORKERS:-auto}` gives today's `auto`.

The variable reaches the child only through the environment, so the gate script, the journal's `command`, `last_gate.command` and the reuse fingerprint stay unchanged, as for the temp dirs of ADR-0042: a gate that passed with 12 workers is not repeated with 2. `orch doctor --gate` probes run without the variable.

Rejected:
- Rewriting `-n auto` in the command text. orch would parse gate commands, and the fingerprint would change at every switch.
- Putting the worker count into the fingerprint. The count changes the run time, not the result.
- Setting the variable for agents. Agents get a lower priority through `nice` (Decision 7); what they run is their prompt's business.

### 7. `nice` lowers the priority of the whole process group

When the active profile sets `nice` > 0 on POSIX, `util.sh(..., group=True)` calls `os.setpriority(os.PRIO_PGRP, p.pid, nice)` right after `Popen`. The child leads its own session (`own_group`), so the call covers every process of the group at that moment, and processes forked later inherit the niceness. This covers agent runs and every gate. On Linux, a process without an explicit I/O priority gets a best-effort I/O priority derived from its niceness, so no separate `ionice` is needed. A failing `setpriority` (`OSError`) is logged once per run and the run continues at normal priority. On Windows the key has no effect and `orch doctor` warns.

Rejected:
- `preexec_fn=os.nice`. `preexec_fn` is unsafe while other threads run, and `sh` starts drain threads.
- Prefixing commands with `nice -n` and `ionice`. External programs, not on Windows, and they change the command text and the fingerprint.
- A separate `ionice` key. It needs the `ioprio_set` system call, which the standard library does not offer.
- Lowering orch's own priority. orch's `git` and `bd` calls are short and keep the loop responsive.

### 8. `schedule.py` is the one place that reads the file

A new module `schedule.py` holds the location rules, the checks, `load(path)`, `reload_if_changed()`, `active(now) -> Active` and `describe(active)` for status and doctor. `Active` is a frozen dataclass with `window`, `profile`, `hold`, `gate_workers`, `nice`, `until` and `next_window`. Pure functions take `now` and the parsed settings, so unit tests need neither a clock nor a process. The loop stores the pass's `Active` in the module (`current()`); the gate and agent runners read it there, so no runner signature grows a profile argument, and outside `orch run` `current()` is the empty `Active`. `orch status` and `orch doctor` take the time from one module-level clock function that integration tests replace. `orch-agent` and the other agent-facing commands never read the file.

Rejected:
- Loading the file inside `Config.load`. `Config` is loaded by every command, `orch-agent` included, and a broken machine file would break commands that have nothing to do with the schedule.

### 9. `orch status` and `orch doctor` show the schedule

`orch status` prints one block after the pauses:

```
Schedule (/home/u/.config/orch/machine.toml, Europe/Berlin):
  now: office (profile office: hold merges, pipeline; gate_workers 2; nice 10)
  next: Mon 18:00 → no window (profile off)
```

Without a file: `Schedule: none (<path> not found)`. With an invalid file: `Schedule: invalid (<file>: <key>: <problem>)`. `orch doctor` registers a check `machine-settings` that passes with the same `now`/`next` text, fails on an invalid file or an unknown time zone, and warns when a profile sets `nice` on Windows. Both commands stay read-only (ADR-0030).

Rejected:
- A new `orch schedule` command. `orch status` already answers "what is orch doing now and why".

## Invariants

The change does not touch "no push", "branch moves only through `merge_into`" or "hooks never stop the loop": a hold delays a merge or a pipeline step but never performs one, never skips an approval and never moves a branch. No hook event is added. The settings file is operator configuration like `orch.toml`: it holds names, times, numbers and kinds from fixed sets, no command, no path that is run and no text that reaches an agent prompt. `ORCH_GATE_WORKERS` is an integer orch formats itself. The `TEST:` line stays the only command taken from a ticket.

## Risks / Trade-offs

- **An agent writes the settings file.** An agent runs as the same user and could, outside its confinement, hold all work or set limits. That is a loss of availability the operator sees in `orch status` and the log; it gains no code execution and no privilege (no negative `nice`). Rated likelihood 2, impact 2: inside the acceptance band of ADR-0044.
- **Slower gates in office hours.** Fewer workers and a lower priority make gates longer, so a merge can wait into the evening. That is the purpose; `hold = ["merges"]` makes it explicit.
- **Gate time statistics mix windows.** The gate-debt median (ADR-0028) can rise because of office-hour gates. The Workflow follow-up compares medians per window before tuning `gate_target_s`.
- **Clock and DST.** Windows use wall-clock times in one zone; on a DST day a window can be an hour shorter or longer. Accepted and documented.
- **Windows without `tzdata`.** A `timezone` key fails there with a message naming the zone; leaving it out uses the system's local zone.

## Migration

Nothing to migrate. Without a settings file every pass, gate environment, process priority, status text and doctor result stays as today, except that `orch doctor` lists the new check as passing with "no settings file".
