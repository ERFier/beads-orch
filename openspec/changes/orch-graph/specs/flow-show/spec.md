## MODIFIED Requirements

### Requirement: One versioned graph document for flow and instances
orch SHALL describe the flow as one JSON document with `"schema": "orch-flow"` and `"v": 1`: levels with nodes (id, type, actor, label, code, sub-level), edges (id, from, to, label, condition, guards, moves, bound), bounds (key, value, default) and guards, plus an instance layer `instances` and `relations`. `orch flow show` SHALL emit the instance layer empty; `orch graph` SHALL fill it. Adding keys or values SHALL keep `v`. (REQ-401)

#### Scenario: JSON document
- **WHEN** `orch flow show --format json` runs
- **THEN** stdout is one JSON object with `schema` `orch-flow`, `v` 1, the repo, three levels, and empty `instances` and `relations`

#### Scenario: Enumerations
- **WHEN** the document is built
- **THEN** every node type is one of `start`, `end`, `task`, `gate`, `wait`, every actor one of `orch`, `agent`, `human`, and every `moves` one of `null`, `base`, `integration`, `release`

#### Scenario: Filled instance layer
- **WHEN** `orch graph --format json` runs in a workspace with open tickets
- **THEN** stdout is one JSON object with `schema` `orch-flow`, `v` 1, the same levels as `orch flow show --format json` for the system repo, and non-empty `instances`

## ADDED Requirements

### Requirement: Optional instance keys are validated
`flowdef.validate` SHALL accept an instance without the optional keys `role`, `loops`, `path` and `queue`, and SHALL return one line naming the instance for each invalid one: `role` not a string or `null`; `loops` with a key that is no bound id of the `ticket` level or a value that is no integer ≥ 0; a `path` record without the strings `step`, `start`, `end`, `outcome`, a finite `duration_s` ≥ 0, or a known `step`; `queue` no integer ≥ 1. A `bool` is no integer. (REQ-438)

#### Scenario: Valid overlay
- **WHEN** an instance has `role` `null`, `loops` `{"sendbacks": 2}`, `path` with one record at `ticket:implement` and `queue` 3
- **THEN** `validate` returns no line for it

#### Scenario: Unknown loop
- **WHEN** an instance has `loops` `{"retries": 1}`
- **THEN** `validate` returns a line naming the instance and `retries`

#### Scenario: Path at an unknown step
- **WHEN** a `path` record has the step `ticket:deploy`
- **THEN** `validate` returns a line naming the instance and `ticket:deploy`

#### Scenario: Boolean queue
- **WHEN** an instance has `queue` `true`
- **THEN** `validate` returns a line naming the instance and `queue`
