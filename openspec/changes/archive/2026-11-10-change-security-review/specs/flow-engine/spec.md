## MODIFIED Requirements

### Requirement: The engine makes every change-level transition
`specs.sync_specs`, `plan_change`, the mini change finish and the merge epilogue SHALL report a fixed outcome and let the engine pick the change-level edge from the stored node. Its effect (finish, security review filing, archive filing, change merge start, branch removal) SHALL run before the save. No other code SHALL finish, file the security review or archive of, start the change merge of, or reopen a change-level record. Stays and holds SHALL keep the node. (REQ-688)

#### Scenario: Tickets done without archive or integration
- **WHEN** every ticket of a Spec Kit change without an integration branch is closed
- **THEN** it moves `tickets → done`, its epic is closed with `All tickets of the spec folder are merged`, and `UnitClosed` with outcome `finished` is published

#### Scenario: OpenSpec change files its archive
- **WHEN** every ticket of an OpenSpec change with an epic is closed and no late child is open
- **THEN** it moves `tickets → archive`, one archive ticket is filed with the change merge priority, and its Archive stands at `start`

#### Scenario: Archived change with an integration branch
- **WHEN** the archive ticket of a change with an integration branch is closed
- **THEN** the change moves `archive → change-merge` and its change merge starts once

#### Scenario: Change merge done
- **WHEN** the merge service merges the change's integration branch into the base
- **THEN** the change moves `change-merge → done` and its integration branch is deleted

#### Scenario: Late child
- **WHEN** every recorded ticket is closed but the epic has another open descendant
- **THEN** the change stays at `tickets`, `waiting_for` names the descendant, and no transition is made

#### Scenario: Mini change closed without a merge
- **WHEN** the epic of a mini change is closed and its branch is not in the base
- **THEN** the mini change moves `tickets → done` by `epic-closed`, its branch is kept, and the epic gets `replan-done`

#### Scenario: Effect fails
- **WHEN** closing the epic raises while a change moves `tickets → done`
- **THEN** the record stays at `tickets`, no `UnitTransitioned` is published, and the next pass reports `tickets-done` again

#### Scenario: Every edge has an effect
- **WHEN** the unit test compares the change-level effect table with the engine-run edges of the change and archive levels
- **THEN** both have the same keys and every registered function resolves

#### Scenario: Security review filed by its edge
- **WHEN** every ticket of change `x` with an integration branch is closed and `general.security_review_role` is not empty
- **THEN** `sync_specs` reports `tickets-done` with the flag `security-review` (read from the change record, not from any Beads label), the change moves `tickets → security-review`, and the effect of that edge files the review ticket before the save
