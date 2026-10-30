## ADDED Requirements

### Requirement: Changes in flight are shown
`orch status` SHALL print one line `Changes in flight: <db> <n>/<max> (<name>, ...)` for each repo whose pipeline records changes in flight, where `<max>` is the repo's `max_changes`. It SHALL print no such line for a repo without changes in flight, and it SHALL read no ticket for it.

#### Scenario: Two changes in flight
- **WHEN** the pipeline of `app` with `max_changes = 2` records changes `y` and `z` in flight
- **THEN** `orch status` prints `Changes in flight: app 2/2 (y, z)`

#### Scenario: None in flight
- **WHEN** no pipeline records a change in flight
- **THEN** `orch status` prints no `Changes in flight:` line
