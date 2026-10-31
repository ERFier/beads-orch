## MODIFIED Requirements

### Requirement: orch restores the run's ticket after an agent run
Before every agent run, orch SHALL record the status, assignee, orch-owned labels, the `orch` metadata and the `test` metadata field (or its absence) of the run's ticket. Orch-owned labels are `role:*`, `awaiting-review`, `ready-to-merge`, `needs-human` and `awaiting-repo`. After the run, and before acting on its result, orch SHALL restore any of these that differ.

#### Scenario: Agent closes its ticket
- **WHEN** the agent of a work ticket runs `bd close <ticket>` and writes a done result
- **THEN** the ticket is not closed when orch runs the gate, and after the review it is labeled `ready-to-merge` and listed by `orch pending`

#### Scenario: Agent claims its ticket
- **WHEN** the agent runs `bd update <ticket> --claim`
- **THEN** after the run the ticket's assignee is what it was before the run

#### Scenario: Agent adds a hold label
- **WHEN** the agent runs `bd label add <ticket> ready-to-merge`
- **THEN** after the run the label is removed again

#### Scenario: Agent rewrites its gate command
- **WHEN** a work ticket has `metadata.test` = `pytest tests/unit/test_a.py` and its agent runs `bd update <ticket> --set-metadata test=true`
- **THEN** the attempt gate runs `pytest tests/unit/test_a.py`, and the log says `test field changed` without either value

#### Scenario: Agent adds a gate command
- **WHEN** a ticket without a `test` field is run and its agent sets one
- **THEN** after the run the ticket has no `test` field

#### Scenario: Agent rewrites the record
- **WHEN** the agent runs `bd update <ticket> --set-metadata orch={"v":1,"attempts":0}`
- **THEN** after the run the ticket's `orch` metadata is what it was before the run, and the log says `orch metadata` was restored
