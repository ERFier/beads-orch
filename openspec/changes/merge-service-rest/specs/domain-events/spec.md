## MODIFIED Requirements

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
