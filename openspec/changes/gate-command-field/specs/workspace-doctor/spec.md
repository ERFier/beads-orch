## ADDED Requirements

### Requirement: Doctor checks that bd supports issue metadata
`orch doctor` SHALL report `fail` with the hint `install bd 1.3.1 or later` when `bd create --help` does not list `--metadata` or `bd update --help` does not list `--set-metadata` or `--unset-metadata`, naming the missing flag. Without these flags orch SHALL still run, log once per database that gate commands stay `TEST:` lines, and write `TEST:` lines as before this change.

#### Scenario: Old bd
- **WHEN** the `bd` on `PATH` has no `--set-metadata` flag
- **THEN** the `bd` line shows `fail` with `bd lacks --set-metadata`, and `orch run --once` still runs a ticket's `TEST:` line as its gate

#### Scenario: Current bd
- **WHEN** `bd create --help` lists `--metadata` and `bd update --help` lists `--set-metadata` and `--unset-metadata`
- **THEN** the `bd` line shows `ok`
