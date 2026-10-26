# Proposal

## Why

- **orch shares its machine with the user's own work.** On 2026-10-24 the user asked that orch leave more of the machine to that work during office hours and use it fully outside them (candidate `beads-orch-awqn`). orch has no notion of time of day today. The only levers are `orch pause --all` (ADR-0030), which holds every ticket start until a human lifts it, and editing the gate commands in `orch.toml`.
- **One gate takes the whole machine.** This repo's merge gate runs `pytest -n auto`, which starts one worker per core: 12 workers on the 12-core, 4 GB devcontainer. One parallel merge gate uses all cores and about 1–2 GB, and two at once on 2026-10-20 caused a test pass to be killed for low memory (notes of `beads-orch-dxl`). Agents and gates start with orch's own priority, so the user's editor and builds compete with them on equal terms.
- **The schedule belongs to the machine, not to the workspace.** On 2026-10-26 the user added that a server has different hours than the user's notebook. The git-tracked `orch.toml` is shared by every host of a workspace, so the schedule and its limits must come from machine-local settings. When a workspace moves (`beads-orch-vws`, `beads-orch-4bz`), the target machine's schedule then applies without an edit.
- **Parallel dispatch is next.** The user wants this to land with or before `beads-orch-dxl`, so that parallel runs are limited during office hours from their first day. `dxl` adds its limits (`max_parallel`, memory reserve, CPU target) to the profiles this change defines.
- **Not measured:** how much CPU time and memory the user's work gains with a lower priority and fewer gate workers, and how much longer a gate takes with them. No requirement depends on these numbers. The Workflow follow-up compares the median merge-gate time per window in `orch metrics` after the release.

This change takes the candidate `beads-orch-awqn`.

Candidates: beads-orch-awqn

## What Changes

- **A machine settings file.** orch reads an optional TOML file outside the workspace: `$ORCH_MACHINE_CONFIG` when set, else `orch/machine.toml` below the user's config directory (`$XDG_CONFIG_HOME` or `~/.config` on POSIX, `%APPDATA%` on Windows). It holds `[schedule]`, its windows and `[profiles.<name>]`. Without the file, orch behaves exactly as today.
- **A schedule of named windows.** Each window has weekdays, a `from` and a `to` time (a window may cross midnight), optional `skip_dates`, and the profile it applies. The schedule has one optional IANA `timezone` (default: the system's local zone) and an optional `default_profile` for the time outside every window. At any instant at most one window is active: the first one in file order that contains the instant.
- **Resource profiles.** A profile has three optional keys:
  - `hold`: a list of kinds of work that do not start while the profile is active: `tickets` (every ticket start and agent run of the loop, the scope of `orch pause --all`), `merges` (the merge pass with its merge gates) and `pipeline` (the next step of a change pipeline, the release step included). Running work finishes.
  - `gate_workers`: a positive integer that orch passes to every gate as the environment variable `ORCH_GATE_WORKERS`. Gate commands read it, for example `pytest -n "${ORCH_GATE_WORKERS:-auto}"`. Without the key the variable is not set.
  - `nice`: an integer 0–19. On POSIX every agent and gate starts with this niceness, applied to its whole process group. On Linux the default I/O priority follows the niceness. On Windows the key is ignored and `orch doctor` warns.
- **Switches without a restart.** At each loop pass orch re-reads the file when its mtime changed, computes the active window and applies its profile to work that starts from then on. It logs once when the window or the profile changes. A file that fails its checks at startup stops `orch run` with exit 2 naming the file and the key; on a reload, orch logs the error and keeps the last valid settings.
- **Shown in `orch status` and `orch doctor`.** Both show the settings file, the active window and profile, and the next switch with its time and the window that follows. `orch doctor` gets a check `machine-settings` that fails on an invalid file and warns on `nice` under Windows.

New file (optional, machine-local, not git-tracked): `machine.toml` with `[schedule]`, `[schedule.windows.<name>]` and `[profiles.<name>]`. New environment variables: `ORCH_MACHINE_CONFIG` (read by orch) and `ORCH_GATE_WORKERS` (set for gates). New module `schedule.py`. No new `orch.toml` key, state field, result-file field, journal field, hook event, kind, label, placeholder, CLI command or dependency. Not BREAKING for `orch.toml` or result files.

Out of scope:
- Which notifications are sent per window: the notification candidate `beads-orch-qdz1` reads the active window from `schedule.py`.
- `max_parallel`, memory reserve and CPU target: `beads-orch-dxl` adds them as profile keys when parallel dispatch exists. Until then, an unknown profile key is rejected.
- A schedule per repo, a schedule in `orch.toml` or keyed by host name in it, and a command that overrides the profile for a day. `orch pause --all --until` stays the way to hold more; editing the file is the way to hold less.
- `ionice` as a separate key and lowering the priority of orch's own `git` and `bd` calls.
- Changing this repo's gate commands to read `ORCH_GATE_WORKERS`: a Workflow follow-up after the release.

## Capabilities

### New Capabilities

- `office-hours`: a machine-local schedule selects a resource profile at each loop pass; the profile holds kinds of work, limits gate workers and lowers the priority of agents and gates; `orch status` and `orch doctor` show it.

### Modified Capabilities

(none)

## Impact

- **Code:** new `src/beads_orch/schedule.py` (file location, checks, active window, next switch); `loop.py` (startup check, reload and switch log per pass, the `tickets`, `merges` and `pipeline` holds); `gitops.py` (`ORCH_GATE_WORKERS` in the gate environment); `util.py` (`sh` applies the niceness to the started process group); `agents.py` and the gate runners pass the niceness; `cli.py` (`orch status`); `doctor.py` (the `machine-settings` check).
- **Tests:** offline. Unit tests in a new `tests/unit/test_schedule.py` (checks, window selection, next switch, with injected times and temp files); unit tests of the holds next to the existing dispatch-hold tests; integration tests for the gate environment, the niceness of a real child process, `orch status` and `orch doctor`. No e2e test. `tests/fakes/` does not change.
- **Docs:** ADR-0045 and its line in `docs/decisions.md`; `docs/architecture.md` (the loop pass, the security model's list of inputs); `docs/extending.md` (a section "Office hours" with an example file, and `ORCH_GATE_WORKERS`); `README.md` (a short section "Office hours" pointing there); `docs/security/threat-model.md` (the settings file as a data store); one `added` changelog fragment.
- **Invariants:** no push, branch moves only through `merge_into`, and hooks never stop the loop stay untouched. A hold only delays work; it never moves a branch or skips an approval. The settings file is operator configuration like `orch.toml`: it holds no command, path to run or text that reaches an agent, and its values are checked before use.
