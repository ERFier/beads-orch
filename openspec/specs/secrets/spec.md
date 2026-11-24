# secrets Specification

## Purpose
TBD - created by archiving change secrets. Update Purpose after archive.

## Requirements

### Requirement: Secret keys accept a reference instead of a value
The `orch.toml` keys `[notify] ntfy_url` and `[notify] ntfy_token` SHALL accept either a string, used as the value as today, or a table `{ secret = "<name>" }` with an optional `env = "<VAR>"`. The name SHALL match `[a-z0-9][a-z0-9-]{0,62}` and `env` SHALL match `[A-Z_][A-Z0-9_]{0,127}`. Loading SHALL NOT read any secret.

#### Scenario: Reference loads
- **WHEN** `orch.toml` has `ntfy_url = { secret = "ntfy-url" }` and neither the environment nor the keyring holds `ntfy-url`
- **THEN** the configuration loads without error

#### Scenario: Literal value keeps working
- **WHEN** `orch.toml` has `ntfy_url = "https://ntfy.example/topic"`
- **THEN** notifications go to that URL as before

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

### Requirement: A reference resolves from the environment, then the keyring
orch SHALL resolve a reference when it uses the value, never at load and without caching it. It SHALL use, in this order, the variable named by `env` or else `ORCH_SECRET_<NAME>` (the name upper-cased with `-` replaced by `_`), then the keyring entry with service `[secrets] keyring_service` (default `beads-orch`) and user name `<name>`. An empty value SHALL count as missing.

#### Scenario: Environment wins
- **WHEN** `ORCH_SECRET_NTFY_URL` is set and the keyring also holds `beads-orch/ntfy-url`
- **THEN** the value from `ORCH_SECRET_NTFY_URL` is used

#### Scenario: Explicit environment name
- **WHEN** the reference is `{ secret = "ntfy-token", env = "NTFY_TOKEN" }` and `NTFY_TOKEN` is set
- **THEN** the value of `NTFY_TOKEN` is used

#### Scenario: Keyring fallback with a workspace service
- **WHEN** no variable is set, `[secrets] keyring_service = "ws-a"` and the keyring holds `ws-a/ntfy-url`
- **THEN** that keyring value is used

#### Scenario: Changed in the keyring while running
- **WHEN** the keyring value of a reference changes while `orch run` runs
- **THEN** the next use of the reference gets the new value without a restart

### Requirement: An unresolved reference names where orch looked
When no source holds a value, the error SHALL name the `orch.toml` key, the reference and every place looked at, and SHALL NOT contain any value. A keyring backend error SHALL be reported by its exception type only.

#### Scenario: Nothing found
- **WHEN** no source holds `ntfy-url`
- **THEN** the error names `[notify] ntfy_url`, `ntfy-url`, `ORCH_SECRET_NTFY_URL` and `beads-orch/ntfy-url`

#### Scenario: Backend raises
- **WHEN** the keyring backend raises `KeyringLocked("item s3cr3t locked")`
- **THEN** the error names `KeyringLocked` and does not contain `s3cr3t`

### Requirement: The keyring is an optional extra
The installed package SHALL declare no required dependency. The extra `keyring` SHALL install the `keyring` package with an upper version bound. Exactly one module of `beads_orch` SHALL import `keyring`, and only inside a function. Without the package, references SHALL resolve from the environment only, and an error that reaches the keyring step SHALL add `pip install "beads-orch[keyring]"`.

#### Scenario: Installed without the extra
- **WHEN** `keyring` is not importable and `ORCH_SECRET_NTFY_URL` is set
- **THEN** `orch` starts and the reference resolves from the environment

#### Scenario: Keyring step without the extra
- **WHEN** `keyring` is not importable and no variable holds `ntfy-url`
- **THEN** the error names the reference and says to install `beads-orch[keyring]`

### Requirement: orch secret set and rm change the keyring
`orch secret set <name>` SHALL store a value under the configured service, read from a hidden prompt on a terminal or the first line of stdin otherwise, and SHALL take no value from its arguments. It SHALL refuse an empty value or a malformed name with exit 2. `orch secret rm <name>` SHALL delete the keyring entry and exit 1 when there was none. Both SHALL exit 2 naming the extra when `keyring` is not installed, and SHALL print no value.

#### Scenario: Set from stdin
- **WHEN** the user runs `printf 'https://ntfy.example/t\n' | orch secret set ntfy-url`
- **THEN** the keyring holds `beads-orch/ntfy-url` = `https://ntfy.example/t` and the output does not contain the value

#### Scenario: Remove a missing entry
- **WHEN** the keyring has no `beads-orch/ntfy-url` and the user runs `orch secret rm ntfy-url`
- **THEN** the command says there was no entry and exits 1

### Requirement: orch secret check and list report sources only
`orch secret check [<name>…]` SHALL print, per name (default: every referenced name), the source or `missing` with the places looked at, and exit 1 when one is missing. `orch secret list` SHALL print every reference of `orch.toml` with its key and source. Neither SHALL print a value or change anything.

#### Scenario: Check reports the source only
- **WHEN** `ntfy-url` is stored in the keyring and the user runs `orch secret check ntfy-url`
- **THEN** the output is `ntfy-url: keyring beads-orch/ntfy-url`, it does not contain the value, and the exit code is 0

#### Scenario: Missing secret
- **WHEN** `orch.toml` refers to `ntfy-token` and no source holds it
- **THEN** `orch secret check` prints `ntfy-token: missing (…)` and exits 1

### Requirement: orch doctor checks secret references
`orch doctor` SHALL run a `host` check `secrets` that reports `ok` with the source for each reference that resolves, `fail` with a hint to `orch secret set <name>` or `ORCH_SECRET_<NAME>` for each that does not, and `warn` for each secret key that holds a non-empty literal string. It SHALL print no value and write nothing. Inside an agent run against the same `orch.toml` it SHALL report the check as skipped without reading the keyring.

#### Scenario: Literal ntfy URL
- **WHEN** `orch.toml` has `ntfy_url = "https://ntfy.example/topic"`
- **THEN** the `secrets` check warns that `[notify] ntfy_url` holds a literal value and does not print the URL

#### Scenario: Unresolved reference
- **WHEN** `ntfy_url = { secret = "ntfy-url" }` and no source holds it
- **THEN** the `secrets` check fails for `[notify] ntfy_url` and its hint names `orch secret set ntfy-url`

### Requirement: Secret values stay out of everything orch writes
orch SHALL NOT write a resolved value to logs, the run journal, state, tickets, prompts, notification titles or hook arguments. A failed ntfy request SHALL be logged with the exception type and HTTP status only.

#### Scenario: ntfy unreachable
- **WHEN** the resolved ntfy URL is `https://ntfy.example/s3cr3t` and the request fails
- **THEN** the log line says `ntfy failed` with the error type and does not contain `s3cr3t`

### Requirement: Child processes run without secret variables
Every child process orch starts SHALL run without the variables whose name starts with `ORCH_SECRET_` and without the `env` variables named by references in the loaded configuration.

#### Scenario: Gate command reads the environment
- **WHEN** orch runs with `ORCH_SECRET_NTFY_URL=s3cr3t` and a ticket's gate command is `env`
- **THEN** the gate output contains neither `ORCH_SECRET_NTFY_URL` nor `s3cr3t`

### Requirement: An unresolved secret never stops the loop
When a notification cannot be sent because a reference does not resolve, orch SHALL log the error and the notification text as it does without `ntfy_url`, and SHALL continue. `orch run` SHALL log one line per unresolved reference at start and SHALL NOT stop for it.

#### Scenario: Unresolved at send time
- **WHEN** `ntfy_url = { secret = "ntfy-url" }` does not resolve and orch notifies `question open`
- **THEN** the log has a line naming `ntfy-url` and the text `question open`, and the loop continues

#### Scenario: Unresolved at start
- **WHEN** `orch run` starts and `ntfy-url` does not resolve
- **THEN** one log line names `ntfy-url` and `[notify] ntfy_url`, and the run continues

### Requirement: ntfy access token
When `[notify] ntfy_token` resolves to a non-empty value, orch SHALL send it as `Authorization: Bearer <token>` with each ntfy request. A token containing a space or a control character SHALL be refused and the notification logged instead of sent.

#### Scenario: Token sent
- **WHEN** `ntfy_token = { secret = "ntfy-token" }` resolves to `tk_abc` and orch notifies
- **THEN** the request carries the header `Authorization: Bearer tk_abc`

#### Scenario: Token with a line break
- **WHEN** the token resolves to `tk\nX-Evil: 1`
- **THEN** no request is sent and the log line names `[notify] ntfy_token` without the token
