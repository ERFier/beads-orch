## MODIFIED Requirements

### Requirement: Malformed references fail at load
Loading SHALL fail, naming the `orch.toml` key, for a reference table with another key, a missing or malformed `secret`, a malformed `env`, a table as the value of any other `[notify]` key except `events`, or a `[secrets]` key other than `keyring_service`. The tables below `[notify.events]` are event settings, never secret references.

#### Scenario: Bad name
- **WHEN** `orch.toml` has `ntfy_url = { secret = "Ntfy URL" }`
- **THEN** loading fails with a message naming `[notify] ntfy_url`

#### Scenario: Extra key in the table
- **WHEN** `orch.toml` has `ntfy_url = { secret = "ntfy-url", value = "x" }`
- **THEN** loading fails with a message naming `[notify] ntfy_url`

#### Scenario: Event settings are not a reference
- **WHEN** `orch.toml` has `[notify.events.info] enabled = false`
- **THEN** the configuration loads and no secret is read

#### Scenario: Table under another notify key
- **WHEN** `orch.toml` has `ntfy_topic = { secret = "topic" }` under `[notify]`
- **THEN** loading fails with a message naming `[notify] ntfy_topic`
