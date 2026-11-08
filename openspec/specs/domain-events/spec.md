# domain-events Specification

## Purpose
TBD - created by archiving change events-outbox. Update Purpose after archive.

## Requirements

### Requirement: Domain events are stored in an outbox before delivery
REQ-581: orch SHALL write each published domain event into the `outbox` section of `state.json`, keyed by its idempotency key `<name>@<unit>#<version>`, before any subscriber is called. The entry SHALL name the subscribers registered for the event at publish time. A publish of a key that is already stored SHALL store and deliver nothing.

#### Scenario: Event stored before the subscriber runs
- **WHEN** a ticket merge publishes `UnitMerged` and a subscriber reads `state.json` from disk
- **THEN** the subscriber finds the entry with its key and with its own name among the subscribers

#### Scenario: Repeated key
- **WHEN** an event with a key that the outbox already holds is published
- **THEN** no entry is added and no subscriber is called

#### Scenario: Round trip
- **WHEN** an event of any type in `EVENT_TYPES` is stored and read back
- **THEN** the read event equals the stored one, its Beads row included

### Requirement: Each subscriber gets each event at most once, also across a restart
REQ-582: orch SHALL write a subscriber's name into the entry's `delivered` list before it calls that subscriber, and SHALL never call a subscriber for an entry that lists it. At dispatcher start, after plugins are loaded, orch SHALL deliver the stored entries that are still pending, in publish order. A subscriber registered after the publish SHALL not get the event.

#### Scenario: Pending event delivered after a restart
- **WHEN** an entry was stored but not delivered before the dispatcher stopped, and the dispatcher starts again
- **THEN** each subscriber the entry names is called once and orch logs `events: delivering 1 pending events`

#### Scenario: Marked but not called
- **WHEN** the dispatcher stopped after the mark of a subscriber and before its call, and it starts again
- **THEN** that subscriber is not called for the entry

#### Scenario: Subscriber added later
- **WHEN** a subscriber is registered after an entry was stored
- **THEN** it is not called for that entry

### Requirement: A subscriber never stops the loop
REQ-583: orch SHALL catch every exception a subscriber raises, log `events: <subscriber> failed on <key>: <error>`, keep the mark and go on with the next subscriber. When the outbox cannot be written, orch SHALL log `events: outbox not written (<error>); delivering <key> in memory` and call the subscribers once each from memory. A subscriber that publishes SHALL not block.

#### Scenario: Failing subscriber
- **WHEN** one of two subscribers raises for an event
- **THEN** the failure is logged, the other subscriber is called, the pass goes on and the failing one is not called again

#### Scenario: Unwritable outbox
- **WHEN** `state.json` cannot be written while an event is published
- **THEN** the write error is logged and each subscriber is called once

#### Scenario: Subscriber publishes
- **WHEN** a subscriber publishes another event while it is called
- **THEN** both events are stored and delivered and nothing deadlocks

### Requirement: Plugin hooks are a subscriber of the outbox
REQ-584: The subscriber `plugin-hooks` SHALL call the hook `merged` with `db`, `ticket` (the event's Beads row) and `branch` (the merged source) for `UnitMerged` of a ticket or change, and `closed_unchanged` with `db`, `ticket` and `target` for a `UnitClosed` with outcome `unchanged`. No module SHALL call these two hooks directly. A failing hook SHALL be logged as before and never stop the loop.

#### Scenario: Merged hook after a ticket merge
- **WHEN** a ticket merges into its base and a plugin registered `@on("merged")`
- **THEN** the hook gets the ticket's row and branch, after the ticket is closed and before the merge notification

#### Scenario: Merged hook after a change merge
- **WHEN** a change merges and a plugin registered `@on("merged")`
- **THEN** the hook gets the epic's row as `ticket` and the integration branch as `branch`

#### Scenario: Raising closed_unchanged hook
- **WHEN** a work ticket closes with no change and a `closed_unchanged` hook raises
- **THEN** orch logs `hook <name> for closed_unchanged failed: <error>` and the pass goes on

#### Scenario: No direct call
- **WHEN** the sources of `beads_orch` are scanned
- **THEN** no call of `emit` with the event name `merged` or `closed_unchanged` exists outside the subscriber

#### Scenario: No merged hook for a release merge
- **WHEN** a release run merges into the release target and a plugin registered `@on("merged")`
- **THEN** the hook is not called, and the outbox entry of the release run's `UnitMerged` is marked for `plugin-hooks`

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
