# ticket-lifecycle-guard Specification

## Purpose
Keeps the lifecycle of the ticket an agent works on in orch's hands: an agent run cannot claim, close, reopen or relabel that ticket behind orch's back, and finished work on a ticket that was closed anyway stays visible until it is merged.

## Requirements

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

### Requirement: Restored changes are reported
When orch restores a field, it SHALL log one line per ticket naming the restored fields with their old and new values. It SHALL append the same text to the ticket's history. A restore alone SHALL NOT count an attempt or change how the run's result is processed.

#### Scenario: Close reverted
- **WHEN** orch reopens a ticket the agent closed
- **THEN** the log and the ticket's history say the agent changed the status from `in_progress` to `closed` and orch restored it

### Requirement: Label changes a role is told to make are kept
For a replan run, orch SHALL keep changes to the run's ticket's `role:*` labels. It SHALL still restore status, assignee and hold labels. Tickets other than the run's ticket SHALL NOT be guarded.

#### Scenario: Replanner swaps the role
- **WHEN** a replan run removes `role:replan` and adds `role:impl-complex` on its ticket
- **THEN** both label changes remain after the run

#### Scenario: Planner closes another ticket
- **WHEN** a spec-delta plan run closes a superseded ticket that is not the run's ticket
- **THEN** that ticket stays closed

### Requirement: Closed tickets with hold labels stay visible
`orch pending` SHALL also list closed tickets that carry `ready-to-merge`, marked as closed. `orch status` SHALL list, per database, closed tickets that carry `ready-to-merge` or `awaiting-review`. These lines tell the human the work was closed before it was merged.

#### Scenario: Commit stranded by an early close
- **WHEN** a ticket is closed but still labeled `ready-to-merge`
- **THEN** `orch pending` lists it with a note that it is closed, and `orch status` lists it under closed tickets with unmerged work

#### Scenario: Nothing stranded
- **WHEN** no closed ticket carries `ready-to-merge` or `awaiting-review`
- **THEN** the output of `orch pending` and `orch status` is unchanged from before this change
