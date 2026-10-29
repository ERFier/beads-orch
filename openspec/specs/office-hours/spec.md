# office-hours Specification

## Purpose
TBD - created by archiving change office-hours. Update Purpose after archive.

## Requirements

### Requirement: Machine settings come from a machine-local file
orch SHALL read its schedule only from an optional TOML file: `$ORCH_MACHINE_CONFIG` when set and non-empty, else `%APPDATA%\orch\machine.toml` on Windows, else `orch/machine.toml` below `$XDG_CONFIG_HOME` or `~/.config`. orch SHALL NOT read a schedule from `orch.toml`. Without the file, no window and no profile SHALL be active and every pass, gate and agent run SHALL behave as before this change.

#### Scenario: File from the environment
- **WHEN** `ORCH_MACHINE_CONFIG` names a valid file with a window `office`
- **THEN** orch uses that file and ignores any file in the user's config directory

#### Scenario: No settings file
- **WHEN** no settings file exists at the resolved path
- **THEN** no profile is active, no work kind is held, `ORCH_GATE_WORKERS` is not set and agents and gates start with orch's own priority

#### Scenario: Schedule in orch.toml is not read
- **WHEN** `orch.toml` contains a `[schedule]` table and no settings file exists
- **THEN** no window is active

### Requirement: The settings file is checked
orch SHALL reject a settings file with an unknown key in `[schedule]`, a window or a profile; a bad name, weekday, time, date or time zone; equal `from` and `to`; an undefined `profile` or `default_profile`; a `hold` entry outside `tickets`, `merges`, `pipeline` or repeated; a `gate_workers`, `max_parallel` or `max_gates` below 1; a `memory_reserve_mb` below 0; a `cpu_target` or `gate_cpu_target` outside 10–100; a `gate_cpu_target` above the same profile's `cpu_target`; a `nice` outside 0–19; or a profile `notify` table that fails the `[notify.events]` check. The message SHALL name the file and the key.

#### Scenario: Unknown profile key
- **WHEN** a profile sets `max_paralel = 2`
- **THEN** loading fails with a message naming the file and `profiles.<name>.max_paralel`

#### Scenario: Undefined profile
- **WHEN** a window sets `profile = "quiet"` and no `[profiles.quiet]` exists
- **THEN** loading fails naming the window's `profile` key

#### Scenario: Unknown time zone
- **WHEN** `[schedule] timezone = "Mars/Base"`
- **THEN** loading fails naming `schedule.timezone` and the zone

#### Scenario: Parallel limits accepted
- **WHEN** a profile sets `max_parallel = 2`, `max_gates = 1`, `memory_reserve_mb = 512`, `cpu_target = 90` and `gate_cpu_target = 60`
- **THEN** the file loads and the profile carries the five values

#### Scenario: CPU target out of range
- **WHEN** a profile sets `cpu_target = 150`
- **THEN** loading fails naming `profiles.<name>.cpu_target`

#### Scenario: Gate CPU target out of range
- **WHEN** a profile sets `gate_cpu_target = 5`
- **THEN** loading fails naming `profiles.<name>.gate_cpu_target`

#### Scenario: Gate CPU target above the agents' target
- **WHEN** a profile sets `cpu_target = 80` and `gate_cpu_target = 90`
- **THEN** loading fails naming `profiles.<name>.gate_cpu_target` and the bound 80

#### Scenario: Gate CPU target without a CPU target
- **WHEN** a profile sets `gate_cpu_target = 60` and no `cpu_target`
- **THEN** the file loads and the profile carries `gate_cpu_target` 60 and no `cpu_target`

#### Scenario: Notification settings in a profile
- **WHEN** profile `night` sets `[profiles.night.notify.info] enabled = false`
- **THEN** the file loads and the profile carries the table

#### Scenario: Unknown event in a profile
- **WHEN** profile `night` sets `[profiles.night.notify.merge-blokced] enabled = false`
- **THEN** loading fails with a message naming the file and `profiles.night.notify.merge-blokced`

### Requirement: One window and one profile are active at a time
At an instant, the active window SHALL be the first window in file order whose weekday, `skip_dates` and `[from, to)` range contain the instant's wall-clock time in the schedule's zone (default: the system zone). A window with `to` before `from` SHALL cross midnight and belong to its start day. The profile SHALL be the window's `profile` (default: its name); outside every window it SHALL be `default_profile` or none.

#### Scenario: Inside a window
- **WHEN** window `office` covers Mon–Fri 08:00–18:00 Europe/Berlin and it is Tuesday 09:30 there
- **THEN** the active window is `office` and its profile is active

#### Scenario: End is exclusive
- **WHEN** it is Tuesday 18:00 in that zone and `default_profile = "off"`
- **THEN** no window is active and profile `off` is active

#### Scenario: Window across midnight
- **WHEN** window `night` has `days = ["fri"]`, `from = "22:00"`, `to = "06:00"` and it is Saturday 05:59
- **THEN** `night` is active, and on Saturday 06:00 it is not

#### Scenario: Skipped date
- **WHEN** `office` lists `skip_dates = ["2026-12-24"]` and it is Thursday 2026-12-24 10:00
- **THEN** `office` is not active

#### Scenario: Overlapping windows
- **WHEN** two windows contain the same instant
- **THEN** the one listed first in the file is active

### Requirement: Profile switches apply at the next loop pass
At each pass `orch run` SHALL re-read the settings file when it changed and SHALL apply the active profile to work that starts in that pass. Work already running SHALL finish unchanged. orch SHALL log one line when the window or profile differs from the last pass and at the first pass. An invalid file SHALL stop `orch run` at startup with exit 2; on a reload orch SHALL log the error once and keep the last valid settings.

#### Scenario: Window starts while a gate runs
- **WHEN** a merge gate started at 07:55 without limits and window `office` with `nice = 10` begins at 08:00
- **THEN** the gate finishes at normal priority, and the next agent or gate starts with niceness 10

#### Scenario: Switch logged once
- **WHEN** three passes run inside `office` after a pass outside it
- **THEN** the log has one line naming `office`, its profile and its end

#### Scenario: File edited while orch runs
- **WHEN** the human changes `nice` from 10 to 5 in the running window
- **THEN** from the next pass agents and gates start with niceness 5, without a restart

#### Scenario: Broken file on reload
- **WHEN** the file becomes invalid TOML while orch runs
- **THEN** orch logs one `schedule reload failed` line naming the file and keeps the last valid profile

#### Scenario: Broken file at startup
- **WHEN** `orch run` starts with an invalid settings file
- **THEN** it exits 2 with a message naming the file and the key, and dispatches nothing

### Requirement: A profile holds kinds of work
While the active profile's `hold` lists `tickets`, orch SHALL start no ticket and no agent run of the loop, as under `orch pause --all`. With `merges` it SHALL skip the merge pass, approved merges included, and keep approvals. With `pipeline` it SHALL start no pipeline step and SHALL write no hold ticket or state for it. Each hold SHALL be logged once when it starts and once when it ends. A kind SHALL be held when the profile or `orch pause --all` holds it.

#### Scenario: Merges held in office hours
- **WHEN** the profile holds `merges` and ticket B is approved and `ready-to-merge` while ticket A is ready
- **THEN** orch dispatches A, does not merge B, keeps B's approval, and merges B at the first pass without the hold

#### Scenario: Pipeline held
- **WHEN** the profile holds `pipeline` and a change pipeline's next step is `release`
- **THEN** no step starts, the pipeline entry is unchanged, and the step starts at the first pass without the hold

#### Scenario: Tickets held
- **WHEN** the profile holds `tickets` and a ticket is ready
- **THEN** orch starts no ticket and no agent run, logs the hold once, and continues the merge pass

### Requirement: A profile limits gate workers
When the active profile sets `gate_workers`, orch SHALL set `ORCH_GATE_WORKERS` to that integer in the environment of every gate it starts, attempt, rerun, merge and release gates and pipeline commands included. Otherwise it SHALL NOT set the variable. The variable SHALL NOT change the gate script, the recorded command or the gate-reuse fingerprint.

#### Scenario: Gate reads the worker count
- **WHEN** the profile sets `gate_workers = 2` and the gate command prints `${ORCH_GATE_WORKERS:-auto}`
- **THEN** the gate output contains `2`, and without the key it contains `auto`

#### Scenario: Reuse across a switch
- **WHEN** a gate passed on a tree without `gate_workers` and the same gate is due on the same tree with `gate_workers = 2`
- **THEN** the gate is reused as before

### Requirement: A profile lowers the priority of agents and gates
On POSIX, when the active profile sets `nice` above 0, every agent run and gate SHALL start with that niceness for its whole process group. A failure to set it SHALL be logged and SHALL NOT fail the run. On Windows the key SHALL have no effect.

#### Scenario: Niceness of a gate and its children
- **WHEN** the profile sets `nice = 10` and a gate command starts a child process that prints its own niceness
- **THEN** the printed niceness is 10

#### Scenario: Priority cannot be set
- **WHEN** setting the priority raises `OSError`
- **THEN** orch logs it and the run continues at normal priority

### Requirement: Status and doctor show the schedule
`orch status` SHALL show the settings file, the zone, the active window and profile with its limits, and the next switch with its time and the following window, or that no file exists, or that the file is invalid with the message. `orch doctor` SHALL have a check `machine-settings` that passes with the same text, fails on an invalid file, and warns when a profile sets `nice` on Windows, `memory_reserve_mb` without `/proc/meminfo`, or `cpu_target` or `gate_cpu_target` without a load average.

#### Scenario: Status inside a window
- **WHEN** `office` (Mon–Fri 08:00–18:00) is active on Monday 10:00 with profile `office` holding `merges`
- **THEN** `orch status` shows `office`, `hold merges`, and the next switch `Mon 18:00` with the window that follows

#### Scenario: Doctor with an invalid file
- **WHEN** the settings file has `nice = 25`
- **THEN** `orch doctor` reports `machine-settings` as failed naming `nice`, and changes nothing

#### Scenario: Doctor without a file
- **WHEN** no settings file exists
- **THEN** `orch doctor` reports `machine-settings` as passed with "no settings file" and the path it looked for

#### Scenario: Limits shown
- **WHEN** the active profile sets `max_parallel = 2` and `max_gates = 1`
- **THEN** the `now:` line of `orch status` and of the `machine-settings` check names both values

#### Scenario: Gate CPU target shown
- **WHEN** the active profile sets `cpu_target = 90` and `gate_cpu_target = 60`
- **THEN** the `now:` line names `cpu_target 90 %; gate_cpu_target 60 %`

#### Scenario: Memory reserve without readings
- **WHEN** a profile sets `memory_reserve_mb` on a machine without `/proc/meminfo`
- **THEN** `orch doctor` warns in `machine-settings` that the memory check is skipped there

#### Scenario: Gate CPU target without a load average
- **WHEN** a profile sets `gate_cpu_target` on a machine where `os.getloadavg` is not available
- **THEN** `orch doctor` warns in `machine-settings` naming `gate_cpu_target` and the profile

### Requirement: The machine settings can name the host
The settings file MAY have a table `[host]` with one key `name`: 1–64 letters, digits, `.`, `_` or `-`, not `unknown`. orch SHALL reject another key or value there, naming the file and the key. A file with only `[host]` SHALL activate no window and no profile. `orch status` and the doctor check `machine-settings` SHALL show the host id and its source: named, from the machine id, or from the hostname. `orch-agent` SHALL NOT read the name.

#### Scenario: Named host
- **WHEN** the settings file sets `[host] name = "xeon-vm"`
- **THEN** `orch status` and `orch doctor` show `host xeon-vm (named)`, and new journal lines have `host` `xeon-vm`

#### Scenario: File with only a host name
- **WHEN** the settings file holds only `[host] name = "xeon-vm"`
- **THEN** it loads, no window and no profile are active, and gates and agents run as without a settings file

#### Scenario: Invalid host name
- **WHEN** the settings file sets `[host] name = "unknown"`, a name with a space, or a key `[host] id`
- **THEN** loading fails with a message naming the file and `host.name` or `host.id`

#### Scenario: No settings file
- **WHEN** no settings file exists and the hostname is `96897809c8ff`
- **THEN** `orch status` shows the 12-hex-digit host id with `from hostname`, and `96897809c8ff` does not appear in its output
