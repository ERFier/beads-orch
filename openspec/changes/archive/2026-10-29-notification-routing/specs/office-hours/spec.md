## MODIFIED Requirements

### Requirement: The settings file is checked
orch SHALL reject a settings file with an unknown key in `[schedule]`, a window or a profile; a bad name, weekday, time, date or time zone; equal `from` and `to`; an undefined `profile` or `default_profile`; a `hold` entry outside `tickets`, `merges`, `pipeline` or repeated; a `gate_workers`, `max_parallel` or `max_gates` below 1; a `memory_reserve_mb` below 0; a `cpu_target` outside 10–100; a `nice` outside 0–19; or a profile `notify` table that fails the `[notify.events]` check. The message SHALL name the file and the key.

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
- **WHEN** a profile sets `max_parallel = 2`, `max_gates = 1`, `memory_reserve_mb = 512` and `cpu_target = 90`
- **THEN** the file loads and the profile carries the four values

#### Scenario: CPU target out of range
- **WHEN** a profile sets `cpu_target = 150`
- **THEN** loading fails naming `profiles.<name>.cpu_target`

#### Scenario: Notification settings in a profile
- **WHEN** profile `night` sets `[profiles.night.notify.info] enabled = false`
- **THEN** the file loads and the profile carries the table

#### Scenario: Unknown event in a profile
- **WHEN** profile `night` sets `[profiles.night.notify.merge-blokced] enabled = false`
- **THEN** loading fails with a message naming the file and `profiles.night.notify.merge-blokced`
