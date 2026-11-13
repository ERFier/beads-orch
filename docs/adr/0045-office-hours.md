# ADR-0045: Office hours: a machine-local schedule of resource profiles

Status: Accepted · Date: 2026-10-26 · Candidate `beads-orch-awqn` · Spec `openspec/changes/office-hours` · Builds on ADR-0030 (`orch pause --all`, the dispatch-hold scope, read-only short commands), ADR-0026 (pipeline steps, the `release` step), ADR-0042 (gate environment outside the reuse fingerprint), ADR-0023 (`orch doctor` checks), ADR-0004 (standard library only: `tomllib`, `zoneinfo`), ADR-0044 (risk rating and acceptance band) · Amended by ADR-0067 (a profile's `notify` table of event settings)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0064](0064-host-in-journal.md) (D2): machine.toml gains a [host] table with name; 0064 status says it amends 0045, 0045 does not list it; [ADR-0067](0067-notification-routing.md) (D3): profile gets a notify table, reversing the rejected per-profile notification settings; [ADR-0086](0086-layered-config.md) (D8): Config.load reads machine.toml as a layer; schedule.py no longer the only reader. Edited in place: 2026-10-26 (beads-orch-56qk.5 plan): REQ index lines added before implementation; replaces the Docs paragraph rule.

## Context

- **orch shares its machine with the user's own work.** On 2026-10-24 the user asked that orch leave more of the machine to that work during office hours and use it fully outside them (candidate `beads-orch-awqn`). orch has no notion of time of day. The only levers are `orch pause --all` (ADR-0030), which holds every ticket start until a human lifts it, and editing the gate commands in `orch.toml`.
- **One gate takes the whole machine.** This repo's merge gate runs `pytest -n auto`: 12 workers on the 12-core, 4 GB devcontainer. One merge gate uses all cores and about 1–2 GB; two parallel gates on 2026-10-20 got a test pass killed for low memory (notes of `beads-orch-dxl`). Agents and gates start with orch's own priority, so the user's editor and builds compete with them on equal terms.
- **The schedule belongs to the machine, not to the workspace.** On 2026-10-26 the user added that a server has different hours than the user's notebook. The git-tracked `orch.toml` is shared by every host of a workspace. When a workspace moves (`beads-orch-vws`, `beads-orch-4bz`), the target machine's schedule must apply without an edit.
- **Parallel dispatch is next.** The user wants this change to land with or before `beads-orch-dxl`, so parallel runs are limited in office hours from their first day. `dxl` adds its limits (`max_parallel`, memory reserve, CPU target) to the profiles defined here.
- **Not measured:** how much CPU time and memory the user's work gains, and how much longer a gate takes. No requirement depends on these numbers; the Workflow follow-up compares the median merge-gate time per window in `orch metrics` after the release.

Code facts the decisions rely on:

- **Loop pass.** `loop.run` starts each pass with `C.reload_if_changed()` (mtime of `orch.toml`), expires pauses, computes the dispatch hold of `orch pause --all` (`state.dispatch_pause`, logged once through `_DISPATCH_HELD`), runs `_merge_pending_ready`, the gate-debt check, `_summarize_waiting(held=...)`, `pipeline.tick` and finally `next_ticket(..., held=...)`. orch dispatches one ticket at a time.
- **Dispatch hold (ADR-0030).** `orch pause --all` holds every ticket start and agent run of the loop, the approval summary included; the merge pass, the gate-debt check and pipeline steps that run no agent continue.
- **Pipeline (ADR-0026).** `pipeline.tick` runs at most one step per repo and pass; `_tick_repo` returns early for a `paused`, `done` or `held` entry.
- **Processes.** Every agent and gate runs through `util.sh(..., group=True)`, which starts the child in its own session on POSIX (`own_group`) and drains its output in threads. `gitops._gate_once` builds the gate environment (`temp_env`, `ORCH_GATE_STATUS`); the reuse fingerprint is `[*gate_shell, setup, command]` and does not cover the environment (ADR-0042 relies on that).
- **Time zones.** `strategies.parse_reset` already uses `zoneinfo`; on Windows without the `tzdata` package `ZoneInfo` fails for every zone.
- **Configuration.** orch reads no per-user or per-machine file today; the lock records `socket.gethostname()` for diagnosis only.

### Requirement numbers

ADR-0044 Decision 5: functional rules go to OpenSpec specs. The eight requirements of `specs/office-hours/spec.md` get ids in spec order and class `spec` in the threat model's Requirement index; tests are named `test_req255_…` … `test_req262_…`.

| ID | Requirement (`office-hours`) |
|---|---|
| REQ-255 | Machine settings come from a machine-local file |
| REQ-256 | The settings file is checked |
| REQ-257 | One window and one profile are active at a time |
| REQ-258 | Profile switches apply at the next loop pass |
| REQ-259 | A profile holds kinds of work |
| REQ-260 | A profile limits gate workers |
| REQ-261 | A profile lowers the priority of agents and gates |
| REQ-262 | Status and doctor show the schedule |

## Decision

### 1. The schedule lives in a machine-local file, not in `orch.toml` (REQ-255)

orch reads one optional TOML file, the first that applies:

1. `$ORCH_MACHINE_CONFIG` when it is set and non-empty;
2. else on Windows `%APPDATA%\orch\machine.toml`;
3. else `$XDG_CONFIG_HOME/orch/machine.toml`, with `~/.config/orch/machine.toml` when `XDG_CONFIG_HOME` is unset or empty.

A missing file means "no schedule": no window, no profile, today's behaviour. A path that exists but is not a readable regular file is an error like a bad key. The file is per machine and per user, so a workspace that moves to another host picks up that host's schedule, and every workspace orch runs on the machine shares it. A `[schedule]` table in `orch.toml` is never read (it stays whatever `Config.load` does with an unknown table today).

Rejected:
- `[schedule]` in `orch.toml`: that file is shared by every host of the workspace (user note of 2026-10-26).
- `[hosts.<hostname>]` in `orch.toml`: devcontainer host names change with every rebuild, and the user's working hours would be committed to a shared repo.
- A file in the workspace's data directory (`.orchestra/`): per workspace, not per machine, and lost when the workspace moves.

### 2. Windows, profiles and one active window (REQ-256, REQ-257)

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

- Window and profile names match `[a-z0-9][a-z0-9_-]{0,39}`. A window's `profile` and `default_profile` must name a defined profile.
- `days` is a non-empty list of `mon`…`sun` without repeats. `from` and `to` are `HH:MM` (00:00–23:59; `to` may also be `24:00`) and differ. When `to` is earlier than `from`, the window crosses midnight and belongs to the day it starts on: `days = ["fri"]`, `from = "22:00"`, `to = "06:00"` covers Friday 22:00 to Saturday 06:00. `skip_dates` names start days.
- Times are wall-clock times in the schedule's zone. An instant is inside a window when its local date (or the previous date, for a window crossing midnight) is a listed weekday not in `skip_dates`, and its local time lies in `[from, to)`.
- When windows overlap, the first window in file order that contains the instant is active. Outside every window the active profile is `default_profile`; without it, no profile is active.
- Unknown keys in `[schedule]`, a window or a profile are rejected, so a typo never silently means "no limit".

Rejected:
- Rejecting overlapping windows at load: overlap across midnight and weekdays is easy to get wrong; "first match wins" is predictable and documented.
- Cron syntax: harder to read and to validate without a dependency, and it describes instants, not intervals.
- A holiday calendar by country: needs data orch does not ship; `skip_dates` covers the user's days off.

### 3. Profile keys: `hold`, `gate_workers`, `nice`; `dxl` adds its own (REQ-256)

- `hold`: a list of distinct work kinds from `tickets`, `merges`, `pipeline` (Decision 5). Default empty.
- `gate_workers`: an integer ≥ 1 (not a `bool`) (Decision 6). Default: not set.
- `nice`: an integer 0–19 (not a `bool`) (Decision 7). Default: not set (today's priority).

A profile without keys is valid and means "no limits". Parallel dispatch (`beads-orch-dxl`) adds `max_parallel`, a memory reserve and a CPU target as profile keys in its own change; until then they are unknown keys and rejected (`profiles.<name>.max_parallel: unknown key`). Per-window notification settings belong to `beads-orch-qdz1`, which reads `schedule.current()` / `schedule.active()` and owns its own settings.

Rejected:
- Accepting `max_parallel` and the other `dxl` limits now: configuration without an effect, and their meaning belongs to the admission control `dxl` designs.
- Notification settings per profile: owned by `beads-orch-qdz1`.
- A negative `nice`: raising the priority needs privileges and is not what the candidate asks for.

### 4. Switches apply at the next loop pass; running work finishes (REQ-258)

At the start of every pass, right after `C.reload_if_changed()`, the loop calls `schedule.reload_if_changed()` (mtime and size of the file, or its absence) and `schedule.active(now)`, which returns the active window (or none), the profile (or none), the next switch instant (or none within 8 days) and the window after it. The loop stores the result (`schedule.current()`) and applies it to every hold check, gate and agent start of that pass. When the window name or the profile name differs from the previous pass, orch logs one line, for example `schedule: office (profile office) until Mon 18:00` or `schedule: no window (profile off) until Tue 08:00`; the first pass after startup logs it too. Work that started before the switch finishes with the profile it started with.

Errors:
- At startup of `orch run` (before the lock's first dispatch, next to the `orch.toml` load), an invalid file prints `orch run: <file>: <key>: <problem>` to stderr and exits 2, like a `ConfigError` of `orch.toml`; nothing is dispatched.
- On a reload, orch logs `schedule reload failed: <file>: <key>: <problem>` once per file version (mtime, size) and keeps the last valid settings. A file removed while orch runs means "no schedule".

Rejected:
- Interrupting or re-nicing running work at a switch: a gate killed at 08:00 loses its run and is retried at full cost; the candidate recommends letting it finish.
- A timer thread for the switch: the loop is serial; the next pass comes within `poll_s` when idle, or after the running ticket.
- Re-reading the file on every pass without the mtime check: the check keeps a pass free of TOML parsing when nothing changed.

### 5. `hold` uses the existing hold points (REQ-259)

- `tickets`: the same scope as `orch pause --all`. `next_ticket` and `_summarize_waiting` get `held=True` when the dispatch pause or the profile holds tickets.
- `merges`: `_merge_pending_ready` is skipped for the pass, the approved merges of ADR-0030 included. Approvals stay stored and are merged at the first pass without the hold. `orch status` shows `merges held by schedule`.
- `pipeline`: `pipeline.tick` starts no step in any repo. A step that already runs finishes. Pipeline entries keep their state; no hold ticket is made and no state field is written.

Each hold is logged once when it starts and once when it ends, next to the switch line (for example `schedule: holding merges, pipeline`). The gate-debt check, the expedite pruning, the notification of human tasks and `orch` commands outside the loop are never held. `orch pause --all` and the schedule combine: a kind is held when either holds it.

Rejected:
- A `release` kind for the release step only: the steps after `release` (install, restart) only make sense right after it, and a kind per step grows with the pipeline; `pipeline` holds them together.
- Writing the hold into `state.json` like `dispatch_pause`: the schedule is computed from the file and the clock at every pass; a stored copy could only go stale.
- Holding the gate-debt check: it reads the journal and files at most one ticket; it starts no gate.

### 6. `gate_workers` reaches gates as `ORCH_GATE_WORKERS` (REQ-260)

When the active profile sets `gate_workers`, orch adds `ORCH_GATE_WORKERS=<n>` (an integer orch formats itself) to the environment of every gate it starts: attempt gates, `gate_rerun`, merge gates, release gates and pipeline `command:` steps that run through the gate shell. orch does not rewrite the command text. A repo opts in by reading the variable, for example `pytest -n "${ORCH_GATE_WORKERS:-auto}"`. Without the key the variable is absent, so that expression gives today's `auto`.

The variable reaches the child only through the environment: the gate script, the journal's `command`, `last_gate.command` and the reuse fingerprint stay unchanged, as for the temp dirs of ADR-0042, so a gate that passed with 12 workers is not repeated with 2. The variable is not set for agents and not for `orch doctor --gate` probes (`gitops.probe_gate`).

Rejected:
- Rewriting `-n auto` in the command text: orch would parse gate commands, and the fingerprint would change at every switch.
- Putting the worker count into the fingerprint: the count changes the run time, not the result.
- Setting the variable for agents: agents get a lower priority through `nice` (Decision 7); what they run is their prompt's business.

### 7. `nice` lowers the priority of the whole process group (REQ-261)

When the active profile sets `nice` > 0 on POSIX, `util.sh(..., group=True)` calls `os.setpriority(os.PRIO_PGRP, p.pid, nice)` right after `Popen`, not through `preexec_fn`. The child leads its own session (`own_group`), so the call covers every process of the group at that moment, and processes forked later inherit the niceness. This covers agent runs and every gate. On Linux a process without an explicit I/O priority gets a best-effort I/O priority derived from its niceness, so no separate `ionice` is needed. A failing `setpriority` (`OSError`) is logged once per run (`priority not lowered for <label>: <error>`) and the run continues at normal priority. On Windows the key has no effect and `orch doctor` warns. orch's own process and its short `git` and `bd` calls (`group=False`) keep their priority.

Rejected:
- `preexec_fn=os.nice`: `preexec_fn` is unsafe while other threads run, and `sh` starts drain threads.
- Prefixing commands with `nice -n` and `ionice`: external programs, not on Windows, and they change the command text and the fingerprint.
- A separate `ionice` key: it needs the `ioprio_set` system call, which the standard library does not offer.
- Lowering orch's own priority: orch's `git` and `bd` calls are short and keep the loop responsive.

### 8. `schedule.py` is the one place that reads the file (REQ-255, REQ-258)

A new module `src/beads_orch/schedule.py` holds the location rules, the checks, the window selection, the per-pass state and the status text. Pure functions take `now` and the parsed settings, so unit tests need neither a clock nor a process. The loop stores the pass's `Active` in the module; the gate and agent runners read it with `current()`, so no runner signature grows a profile argument, and outside `orch run` `current()` is the empty `Active`. `orch status` and `orch doctor` take the time from one module-level clock function (`schedule.now`) that integration tests replace. `orch-agent` (`agentcli`) and the other agent-facing commands never import `schedule` and never read the file.

Rejected:
- Loading the file inside `Config.load`: `Config` is loaded by every command, `orch-agent` included, and a broken machine file would break commands that have nothing to do with the schedule.

### 9. `orch status` and `orch doctor` show the schedule (REQ-262)

`orch status` prints one block after the pauses:

```
Schedule (/home/u/.config/orch/machine.toml, Europe/Berlin):
  now: office (profile office: hold merges, pipeline; gate_workers 2; nice 10)
  next: Mon 18:00 → no window (profile off)
```

Without a file: `Schedule: none (<path> not found)`. With an invalid file: `Schedule: invalid (<file>: <key>: <problem>)`. `orch doctor` registers a host check `machine-settings` that passes with the same `now`/`next` text (or `no settings file (<path>)`), fails on an invalid file or an unknown time zone, and warns when a profile sets `nice` on Windows. Both commands stay read-only (ADR-0030): they load the file themselves and never write state.

Rejected:
- A new `orch schedule` command: `orch status` already answers "what is orch doing now and why".

### Non-goals

- Parallel dispatch and its limits (`beads-orch-dxl`), notification routing (`beads-orch-qdz1`).
- Stopping or slowing work that already runs when a window starts.
- A per-repo schedule, a schedule in `orch.toml` or keyed by host name in it, a command that overrides the profile for a day. `orch pause --all --until` stays the way to hold more; editing the file is the way to hold less.
- Changing this repo's gate commands to read `ORCH_GATE_WORKERS`: a Workflow follow-up after the release.

## Invariants

The change does not touch "no push", "branch moves only through `merge_into`" or "hooks never stop the loop": a hold delays a merge or a pipeline step but never performs one, never skips an approval and never moves a branch. No hook event is added. The settings file is operator configuration like `orch.toml`: it holds names, times, numbers and kinds from fixed sets, no command, no path that is run and no text that reaches an agent prompt, and every value is checked before use. `ORCH_GATE_WORKERS` is an integer orch formats itself. The `TEST:` line stays the only command taken from a ticket. No new subprocess is started and no `shell=True` is used; `os.setpriority` acts only on the process group orch has just started.

## Consequences and risks

| Risk | Rating (ADR-0044) | Treatment |
|---|---|---|
| **An agent writes the settings file.** An agent runs as the same user and could, outside its confinement, hold all work or set limits. That is a loss of availability the operator sees in `orch status` and the log; it gains no code execution and no privilege (no negative `nice`, no command or path in the file). | L2 / I2 | Accepted (band) |
| **Slower gates in office hours.** Fewer workers and a lower priority make gates longer, so a merge can wait into the evening. | — (intended) | That is the purpose; `hold = ["merges"]` makes it explicit. |
| **Gate time statistics mix windows.** The gate-debt median (ADR-0028) can rise because of office-hour gates. | — | The Workflow follow-up compares medians per window before tuning `gate_target_s`. |
| **Clock and DST.** Windows use wall-clock times in one zone; on a DST day a window can be an hour shorter or longer. | — | Accepted and documented in `docs/extending.md`. |
| **Windows without `tzdata`.** A `timezone` key fails there. | — | The message names the zone; leaving the key out uses the system's local zone. |

Other consequences:

- Without a settings file every pass, gate environment, process priority, status text and doctor result stays as today, except that `orch doctor` lists `machine-settings` as passing with "no settings file".
- Contract surface: new environment variables `ORCH_MACHINE_CONFIG` (read by orch) and `ORCH_GATE_WORKERS` (set for gates only); a new optional machine-local file. **No** new `orch.toml` key, state field, result-file field, journal field, hook event, kind, label, prompt placeholder, CLI command or dependency (`tomllib` and `zoneinfo` are standard library, ADR-0004). Not BREAKING for `orch.toml` or result files.
- `tests/fakes/` (fake `bd`, fake agent) is unchanged; the bundled prompts are unchanged.
- One `added` changelog fragment for the change.

## Implementation guidance

### `src/beads_orch/schedule.py` (new; standard library only; imports `util.log` at most)

```python
KINDS = ("tickets", "merges", "pipeline")
NAME_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

class ScheduleError(ValueError):
    """`<file>: <key>: <problem>`; str() is the full message."""
    def __init__(self, path: Path, key: str, problem: str) -> None: ...

@dataclass(frozen=True)
class Profile:
    name: str
    hold: tuple[str, ...] = ()          # subset of KINDS, file order, no repeats
    gate_workers: int | None = None     # >= 1
    nice: int | None = None             # 0..19

@dataclass(frozen=True)
class Window:
    name: str
    days: frozenset[int]                # 0 = mon .. 6 = sun
    start: int                          # minutes after midnight, 0..1439
    end: int                            # 1..1440, != start; end < start crosses midnight
    profile: str
    skip_dates: frozenset[date]

@dataclass(frozen=True)
class Settings:
    path: Path
    tz: tzinfo                          # ZoneInfo(timezone) or the system's local zone
    tz_name: str                        # shown in status
    default_profile: str | None
    windows: tuple[Window, ...]         # file order
    profiles: Mapping[str, Profile]

@dataclass(frozen=True)
class Active:
    window: str | None = None
    profile: Profile | None = None
    hold: frozenset[str] = frozenset()
    gate_workers: int | None = None
    nice: int | None = None
    until: datetime | None = None       # next switch, aware; None if none within 8 days
    next_window: str | None = None      # window active after `until` (None = no window)

def settings_path(env: Mapping[str, str] | None = None, *, windows: bool | None = None) -> Path: ...
def load(path: Path) -> Settings | None:            # None when the file is missing; ScheduleError otherwise
def active(settings: Settings | None, now: datetime) -> Active: ...   # pure
def describe(settings: Settings | None, act: Active, *, path: Path, error: str | None = None) -> list[str]: ...
def reload_if_changed() -> None:     # (mtime_ns, size) or absence; logs `schedule reload failed: …` once per version
def update(now: datetime) -> Active: # loop only: active(...) into the module, switch/hold log lines
def current() -> Active:             # the pass's Active; Active() outside `orch run`
def now() -> datetime:               # the one clock status/doctor use; tests replace it
```

Error paths: missing file → `None`; not a regular file, unreadable, `tomllib.TOMLDecodeError`, bad type or value, unknown key, undefined profile, `ZoneInfoNotFoundError` → `ScheduleError` with the dotted key (`schedule.timezone`, `schedule.windows.office.from`, `profiles.office.max_parallel`). `active()` never raises. The next switch is found by scanning window edges over the next 8 local days (wall-clock, DST as the zone says).

### Callers

- `loop.py`: at `orch run` start, `schedule.load(schedule.settings_path())`, `ScheduleError` → stderr `orch run: <msg>`, exit 2, before any dispatch. Per pass after `C.reload_if_changed()`: `schedule.reload_if_changed()`, `act = schedule.update(now)`; `held = dispatch-held or "tickets" in act.hold` for `_summarize_waiting` and `next_ticket`; skip `_merge_pending_ready(s)` when `"merges" in act.hold`; skip `pipeline.tick` step starts when `"pipeline" in act.hold` (no state write, no hold ticket).
- `gitops.py`: `_gate_once` adds `{"ORCH_GATE_WORKERS": str(n)}` to the run's `extra_env` when `schedule.current().gate_workers` is set and the call is not `probe_gate`; the fingerprint, gate script and recorded command are untouched.
- `util.py`: `sh(..., group=True)` gains a keyword `nice: int | None = None`; after `Popen`, on POSIX with `nice`, `os.setpriority(os.PRIO_PGRP, p.pid, nice)` inside `try/except OSError` (logged, run continues). `agents.run_agent` and `_gate_once` pass `nice=schedule.current().nice`; `probe_gate` passes none.
- `cli.py` `cmd_status`: the Decision 9 block after the pauses, from `schedule.load` + `schedule.active(schedule.now())` + `describe`; `ScheduleError` → the `invalid` line, exit status unchanged.
- `doctor.py`: `register(Check("machine-settings", "host", fn, needs_config=False, doc="machine-local schedule and profiles"))`.
- `agentcli.py`: unchanged; it must not import `schedule`.

### Tests (offline; no e2e; `tests/fakes/` unchanged)

- `tests/unit/test_schedule.py`: `test_req255_…` (path resolution with injected env, missing file), `test_req256_…` (each rejected key and message, the spec's three scenarios), `test_req257_…` (inside, exclusive end, across midnight, skipped date, overlap), the next-switch computation.
- Next to the dispatch-hold unit tests: `test_req258_…` (switch logged once, reload error once, last valid kept) and `test_req259_…` (tickets, merges, pipeline holds).
- `tests/integration/`: `test_req260_…` (gate prints `${ORCH_GATE_WORKERS:-auto}`; reuse across a switch), `test_req261_…` (a real child prints its niceness 10, POSIX only; `OSError` logged), `test_req262_…` (`orch status` and `orch doctor` with an injected clock, invalid file, no file), `test_req255_…` flow for startup exit 2.

### Docs

`docs/architecture.md` (module row for `schedule.py`, the loop pass, the security model's list of inputs), `docs/extending.md` (section "Office hours" with the example file, `ORCH_MACHINE_CONFIG`, `ORCH_GATE_WORKERS`, DST and `tzdata` notes), `README.md` (short "Office hours" section pointing there), `docs/security/threat-model.md` (the settings file as a data store, the accepted risk row, and the Requirement index lines `| REQ-255 | spec | office-hours: … |` … `| REQ-262 | … |`, added once `openspec/specs/office-hours/spec.md` exists, because `tests/unit/test_req_index.py` resolves `spec` lines only against living specs), one `added` fragment.

## Migration

Nothing to migrate. Workspaces without a settings file behave as before; a machine opts in by creating the file. A repo that wants fewer gate workers in a window changes its gate command to read `ORCH_GATE_WORKERS`, for example `pytest -n "${ORCH_GATE_WORKERS:-auto}"`.

## Amendment (2026-10-26, beads-orch-56qk.5 plan)

The Requirement index lines REQ-255..262 are added before implementation, and the requirement-index guard accepts capabilities of open changes (`openspec/changes/*/specs/<capability>/spec.md`), because the living spec exists only after the archive and every merge into the integration branch runs the full gate; this replaces the Docs paragraph's statement that the lines are "added once `openspec/specs/office-hours/spec.md` exists".
