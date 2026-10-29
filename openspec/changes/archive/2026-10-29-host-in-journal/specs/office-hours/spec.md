## ADDED Requirements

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
