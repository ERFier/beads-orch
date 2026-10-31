## ADDED Requirements

### Requirement: Doctor checks the configuration layers
The host check `config-layers` SHALL report one line per scope with its source and state. It SHALL report `fail` for an ignored repo file or an unresolved team pin, naming the reason. It SHALL report `warn` for an unknown top-level table in `machine.toml` and for `[schedule]`, `[profiles]` or `[host]` in `orch.toml`, and `ok` otherwise.

#### Scenario: Ignored repo file
- **WHEN** `app`'s repo file sets a key the repo scope may not set
- **THEN** the `config-layers` line of `app`'s repo scope shows `fail` naming the key, and `orch doctor` exits 1

#### Scenario: Schedule in orch.toml
- **WHEN** `orch.toml` holds a `[schedule]` table
- **THEN** a `config-layers` line shows `warn` saying `[schedule]` belongs in `machine.toml`

#### Scenario: All layers fine
- **WHEN** the user file is absent and `orch.toml` and `machine.toml` load without stray tables
- **THEN** `config-layers` shows `ok` lines and the user scope as `absent`
