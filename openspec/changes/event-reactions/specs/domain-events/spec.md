## MODIFIED Requirements

### Requirement: Merges, no-change closes and archives emit domain events
REQ-585: After a ticket or change merge has closed its ticket, orch SHALL publish `UnitMerged` (source, target, merge commit, change key or empty) and `UnitClosed` with outcome `merged` for the ticket, or for the change of a change merge. It SHALL publish `ChangeArchived` (target, commit) when the merged ticket is its change's archive ticket, `UnitClosed` with outcome `unchanged` for a no-change close, and with outcome `finished` for a change closed without a change merge.

#### Scenario: Ticket merge
- **WHEN** ticket `t-1` of repo `r` merges into `main`
- **THEN** the outbox holds `UnitMerged@ticket:r:t-1#1` with target `main` and `UnitClosed@ticket:r:t-1#1` with outcome `merged`

#### Scenario: Archive ticket merge
- **WHEN** the archive ticket of change `c` merges
- **THEN** the outbox also holds a `ChangeArchived` entry for `change:<db>:c` with the branch it merged into as target and that branch's tip as commit

#### Scenario: Failed close
- **WHEN** the ticket cannot be closed after its merge
- **THEN** no event is published

#### Scenario: Second merge of a reopened ticket
- **WHEN** a reopened ticket merges again while its first events are still stored
- **THEN** its new events carry version 2 and are delivered

#### Scenario: Ticket of a change branch
- **WHEN** ticket `t-2` of change `c` merges into the integration branch `feature/c`
- **THEN** its `UnitMerged` names the change key of `c` as `change`

#### Scenario: Change closed without a change merge
- **WHEN** `specs._finish` closes the change ticket of `c` in a repo without an integration branch
- **THEN** the outbox holds `UnitClosed` of `change:<db>:c` with outcome `finished` and the change ticket's row

### Requirement: The outbox keeps only recent and pending entries
REQ-586: orch SHALL drop the Beads row and the `data` of an entry once every subscriber it names is marked, and SHALL remove such an entry 7 days after its event time. A stored entry with an unknown event name or a bad field SHALL be skipped, logged as `events: skipped stored entry <key>: <why>`, never delivered and removed like a delivered one.

#### Scenario: Delivered entry loses its row
- **WHEN** every subscriber of an entry has been marked
- **THEN** the stored entry keeps its key, event fields and marks, but no Beads row and no `data`

#### Scenario: Old entry removed
- **WHEN** a fully delivered entry is more than 7 days old at a drain
- **THEN** it is removed from `state.json`

#### Scenario: Unknown event name
- **WHEN** the outbox holds an entry whose event name is not in `EVENT_TYPES`
- **THEN** it is logged as skipped, no subscriber is called and the dispatcher keeps running

#### Scenario: Bad data value
- **WHEN** a stored entry's `data` holds a list
- **THEN** it is logged as skipped and no subscriber is called
