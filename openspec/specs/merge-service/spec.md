# merge-service Specification

## Purpose
TBD - created by archiving change merge-service. Update Purpose after archive.

## Requirements

### Requirement: One merge service runs the ticket merges in a fixed order
REQ-620: A ticket merge into the base or into a change branch SHALL run through `MergeService.merge` in this order: pre-merge checks, sync of the source with its target, head pinned and checked against the approval, gate in the spec's scope, `merge_into`, then the epilogue. A target that moved during the gate SHALL be retried once. Results, kinds, texts and log lines SHALL stay as before.

#### Scenario: Ticket merged into the base
- **WHEN** ticket `t-1` with a passing gate is merged with `do_merge`
- **THEN** it returns `(True, "", "")`, `main` has a merge commit of `t-1`'s branch, and the ticket is closed with reason `Merged into main`

#### Scenario: Target moved during the gate
- **WHEN** `main` moves while the merge gate of `t-1` runs, and again during the second gate
- **THEN** the gate runs twice, two `gate_discarded` journal lines are written, and `do_merge` returns kind `moved`

#### Scenario: Head moved after the approval
- **WHEN** `t-1` was approved at tip `a` and its branch head is `b`, which is no base merge onto `a`
- **THEN** `do_merge` returns kind `approval-moved`, and no gate runs

#### Scenario: Failing gate
- **WHEN** the merge gate of `t-1` fails with a code failure
- **THEN** `do_merge` returns kind `gate` with the text `After merging main: ` and the gate's reason, and `main` does not move

### Requirement: A MergeSpec describes each ticket merge kind
REQ-621: Each merge SHALL be described by a `MergeSpec`: kind, source, target, gate scope, sync rule, approval policy, conflict handling and after-effects. A ticket of a change merging into its change branch SHALL get kind `ticket-into-change-branch`, scope `integration` and decision scope `change:<name>`. Every other ticket SHALL get `ticket-into-base`, scope `full` and decision scope `base`.

#### Scenario: Member of a change
- **WHEN** the spec of ticket `t-2` of change `c`, whose integration branch is `feature/c`, is built
- **THEN** it has kind `ticket-into-change-branch`, target `feature/c`, scope `integration` and change key `<db>:<folder of c>`

#### Scenario: Policy merge
- **WHEN** the spec of `t-1` is built for an automatic merge with the decided tip `a`
- **THEN** its approval policy accepts only `a` and is not a human approval

### Requirement: The old ticket merge path is removed and one epilogue remains
REQ-622: `gitops.do_merge` SHALL keep its signature and results, hand a change epic to the change merge and every other ticket to the merge service. No other code SHALL merge a ticket with `merge_into`. Ticket merges, change merges and the crash recovery SHALL share the service's epilogue: after-effects, close, transition, then events.

#### Scenario: Recovery after a crash
- **WHEN** `merge_into` merged `t-1` and orch stopped before the close, and the dispatcher starts again
- **THEN** `t-1` is closed with reason `Merged into main`, and the outbox holds one `UnitMerged` of `t-1`

#### Scenario: Change merge epilogue
- **WHEN** change `c` merges into the base
- **THEN** its epic is closed with reason `Change merged into main` and the outbox holds `UnitMerged` of `change:<db>:c`, as before

#### Scenario: Second path found
- **WHEN** the boundary test scans a module that calls `merge_into` for a ticket outside the merge service
- **THEN** the test fails and names the module and line

### Requirement: Ticket events carry the saved ticket record version
REQ-623: Before it publishes, a ticket merge or no-change close SHALL write its transition to the ticket record and save the state. Its events SHALL carry the version that save stored. The bus SHALL keep a version above 0 that the caller sets and number only version 0 by the outbox rule. A key already stored SHALL be logged as `events: <key> already stored; not published again`.

#### Scenario: Two jobs advance the same ticket
- **WHEN** two jobs loaded `t-1` at version 7, one writes a review request and saves, and the other merges `t-1`
- **THEN** the merge's events carry version 9, the version its save stored, not 8

#### Scenario: No-change close
- **WHEN** ticket `t-3` closes without a change and its save stores version 4
- **THEN** the outbox holds `UnitClosed@ticket:<db>:t-3#4` with outcome `unchanged`

#### Scenario: Change merge keeps the outbox rule
- **WHEN** change `c` merges for the first time
- **THEN** its events carry version 1

### Requirement: The parity matrix checks the ticket merge kinds
REQ-624: The parity rows `ticket-into-base` and `ticket-into-change-branch` SHALL merge one ticket through the merge service with in-memory ports and check that exactly one `UnitMerged` is published. The rows of the merge kinds that do not run through the service yet SHALL stay strict xfails.

#### Scenario: Ticket kinds checked
- **WHEN** the parity test runs
- **THEN** both ticket rows pass without an xfail marker, and the other six rows are reported as expected failures
