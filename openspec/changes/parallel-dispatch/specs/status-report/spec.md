## ADDED Requirements

### Requirement: Running jobs and waiting starts are shown
`orch status` SHALL list, with the limits `max_parallel` and `max_gates`, every running job of `orch run` with its id, kind, ticket or target, start time and the agent run or gate it is in, and every waiting start with its reason and estimates. Without running jobs it SHALL say `Jobs: none`. It SHALL read this from orch's data directory and SHALL start or write nothing.

#### Scenario: Two jobs and a waiting gate
- **WHEN** a ticket job for `app-12` and a merge job for `app/develop` run, and `app-14`'s attempt gate waits for `max_gates`
- **THEN** `orch status` lists both jobs and `app-14 attempt gate: max_gates 1 reached`

#### Scenario: No job runs
- **WHEN** `orch run` is not running or runs no job
- **THEN** `orch status` prints `Jobs: none`
