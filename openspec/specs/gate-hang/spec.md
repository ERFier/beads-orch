# gate-hang Specification

## Purpose
TBD - created by archiving change gate-runtime. Update Purpose after archive.

## Requirements

### Requirement: The hang thresholds are configured
`[general] gate_hang_idle_s` SHALL be an integer, 0 (check off) or 60 to 86 400, default 600. `[general] gate_hang_factor` SHALL be a number from 1 to 100, default 2. Both SHALL be class `exec`, so the machine layer and `orch.toml` may set them. Any other value SHALL be a configuration error naming the key: commands that load the config exit 2, and a reload keeps the previous configuration. (REQ-538)

#### Scenario: Defaults
- **WHEN** no layer sets either key
- **THEN** `orch config show` shows `gate_hang_idle_s` 600 and `gate_hang_factor` 2

#### Scenario: Stretch out of range
- **WHEN** `orch.toml` sets `gate_hang_idle_s = 30`
- **THEN** every `orch` command that loads the config exits 2 naming `gate_hang_idle_s`

#### Scenario: Factor out of range on reload
- **WHEN** a running dispatcher reloads a config with `gate_hang_factor = 0.5`
- **THEN** it logs the error naming `gate_hang_factor` and keeps the previous configuration

#### Scenario: Machine layer
- **WHEN** the machine layer sets `gate_hang_idle_s = 1200`
- **THEN** the hang check of every local gate on that host uses 1200

### Requirement: orch stops a gate whose processes use no CPU
While a local gate runs, orch SHALL read the CPU time of its process group from `/proc` about once per second. The gate SHALL count as hung when it has run, after admission, longer than `gate_hang_factor` times its estimate (or has no estimate), and the group's CPU time grew by less than 1 % of one CPU over the last `gate_hang_idle_s`. orch SHALL then end the group as on a timeout. Without readings, or with `gate_hang_idle_s = 0`, only `timeout_s` SHALL apply. (REQ-539)

#### Scenario: Hung attempt gate
- **WHEN** an attempt gate's estimate is 287 s, `gate_hang_idle_s` is 600, and its processes stop using CPU 300 s after the start
- **THEN** orch ends the gate's process group once the stretch without CPU reaches 600 s, before `timeout_s`

#### Scenario: Busy gate
- **WHEN** a gate runs three times as long as its estimate while its process group keeps using CPU
- **THEN** orch does not stop it, and only `timeout_s` ends it

#### Scenario: Quiet before the multiple
- **WHEN** a gate with an estimate of 2 000 s and `gate_hang_factor` 2 uses no CPU from 100 s to 900 s and then works again
- **THEN** orch does not stop it, because it had not run longer than 4 000 s

#### Scenario: Check off
- **WHEN** `gate_hang_idle_s = 0`, or the platform has no `/proc`
- **THEN** a gate without CPU use runs until `timeout_s`, as before this change

#### Scenario: Remote backend
- **WHEN** a stage runs a remote gate backend
- **THEN** no hang check applies to it

### Requirement: A hang is reported as a hang
A hung gate's journal line SHALL keep outcome `timeout` and add `hang`, an object with `idle_s` and `after_s`. Every local gate line with CPU readings SHALL carry `idle_max_s`, its longest stretch below the CPU threshold rate. The log line SHALL say `gate hung: no CPU for N s after M s` with the estimate, and the finding SHALL start `Acceptance gate hung`. The gate kind SHALL stay as for a timeout. Readers SHALL accept lines without both fields. (REQ-540)

#### Scenario: Hung gate recorded
- **WHEN** orch stops an attempt gate of `app-7` after 900 s, 600 s of them without CPU
- **THEN** its journal line has outcome `timeout` and `hang` `{"idle_s": 600, "after_s": 900}`, and the agent's finding starts `Acceptance gate hung`

#### Scenario: Normal gate records its longest quiet stretch
- **WHEN** a merge gate passes on Linux
- **THEN** its journal line has an integer `idle_max_s` of at least 0 and no `hang` field

#### Scenario: Older lines
- **WHEN** the journal holds gate lines with outcome `timeout` written before this change
- **THEN** `orch metrics`, `orch logs` and the estimates read them as before
