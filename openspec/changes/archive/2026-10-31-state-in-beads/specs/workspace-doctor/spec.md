## ADDED Requirements

### Requirement: Doctor checks that bd supports metadata and claims
`orch doctor` SHALL report `fail` with the hint `install bd 1.3.1 or later` when `bd update --help` does not list `--set-metadata` or `--claim`, naming the missing flag. Without these flags orch SHALL still run, log once per database that shared state stays local, and keep the behaviour it had before shared state.

#### Scenario: Old bd
- **WHEN** the `bd` on `PATH` has no `--set-metadata` flag
- **THEN** the `bd` line shows `fail` with `bd lacks --set-metadata`, and `orch run --once` still dispatches with `state.json` only

#### Scenario: Current bd
- **WHEN** `bd update --help` lists both flags
- **THEN** the `bd` line shows `ok`
