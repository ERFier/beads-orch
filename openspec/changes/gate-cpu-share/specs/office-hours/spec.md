## MODIFIED Requirements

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
