## ADDED Requirements

### Requirement: Base conflicts take the conflict bound in the ticket level
`flowdef` SHALL define the bound `conflict-sendbacks` (key `general.max_conflict_sendbacks`, default 3) on the `base conflict` edges out of `post-run-checks`, `review` and `merge`, with a `conflicts used up` edge to `needs-human` from each. The merge path SHALL report `base-conflict` for a base-sync conflict and `merge-failed` otherwise. The engine SHALL check `conflict_sendbacks` against its bound, then count it. (REQ-682)

#### Scenario: Base-sync conflict at merge
- **WHEN** the engine is asked for node `merge`, outcome `base-conflict`, `conflict_sendbacks` 0, `sendbacks` 3 and the default bounds
- **THEN** it picks the edge `merge>implement:base conflict`, gives `conflict_sendbacks` 1 and leaves `sendbacks` 3

#### Scenario: Red merge gate
- **WHEN** the engine is asked for node `merge`, outcome `merge-failed`, `sendbacks` 0 and `conflict_sendbacks` 3
- **THEN** it picks the edge `merge>implement:send-back` and gives `sendbacks` 1

#### Scenario: Conflicts used up
- **WHEN** the engine is asked for node `post-run-checks`, outcome `base-conflict` and `conflict_sendbacks` 3 with the default bound
- **THEN** it picks the edge `post-run-checks>needs-human:conflicts used up` and counts nothing

#### Scenario: The definition shows the bound
- **WHEN** the user runs `orch flow show --level ticket --format json`
- **THEN** the bounds include `conflict-sendbacks` with the key `general.max_conflict_sendbacks`, and `flowdef.validate` accepts the document
