## MODIFIED Requirements

### Requirement: Merges, no-change closes and archives emit domain events
REQ-585: After a ticket or change merge has closed its ticket, orch SHALL publish `UnitMerged` (source, target, merge commit, change key or empty) and `UnitClosed` with outcome `merged` for the ticket, or for the change of a change merge. It SHALL publish `ChangeArchived` (target, commit) when the merged ticket is its change's archive ticket, `UnitClosed` with outcome `unchanged` for a no-change close, and with outcome `finished` for a change closed without a change merge.

#### Scenario: Ticket merge
- **WHEN** ticket `t-1` of repo `r` merges into `main` and the merge transition saves its record at version 5
- **THEN** the outbox holds `UnitMerged@ticket:r:t-1#5` with target `main` and `UnitClosed@ticket:r:t-1#5` with outcome `merged`

#### Scenario: Archive ticket merge
- **WHEN** the archive ticket of change `c` merges
- **THEN** the outbox also holds a `ChangeArchived` entry for `change:<db>:c` with the branch it merged into as target and that branch's tip as commit

#### Scenario: Failed close
- **WHEN** the ticket cannot be closed after its merge
- **THEN** no event is published

#### Scenario: Second merge of a reopened ticket
- **WHEN** a reopened ticket merges again while its first events are still stored
- **THEN** its new events carry the version its second merge transition saved, which is higher than the first, and are delivered

#### Scenario: Ticket of a change branch
- **WHEN** ticket `t-2` of change `c` merges into the integration branch `feature/c`
- **THEN** its `UnitMerged` names the change key of `c` as `change`

#### Scenario: Change closed without a change merge
- **WHEN** `specs._finish` closes the change ticket of `c` in a repo without an integration branch
- **THEN** the outbox holds `UnitClosed` of `change:<db>:c` with outcome `finished` and the change ticket's row
