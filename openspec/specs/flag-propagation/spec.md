# flag-propagation Specification

## Purpose
TBD - created by archiving change flag-propagation. Update Purpose after archive.

## Requirements

### Requirement: Units created for a parent publish events
REQ-667: When orch creates the change ticket of a batch, a propose or plan ticket, a change's archive, test-debt or resolution ticket, or a bug batch epic, it SHALL publish `UnitCreated` with the parent unit and `data` `ticket`, `role` and `sources` (source ids or empty). When it records new planned tickets of a change it SHALL publish `ChangePlanned` with `data` `epic` and `tickets`. A failed publish SHALL be logged and SHALL NOT fail the creation.

#### Scenario: Change ticket of a batch
- **WHEN** the `propose` step of run `r1` in `app` creates change ticket `app-9` for batch `x` with candidates `app-3` and `app-4`
- **THEN** the outbox holds `UnitCreated` with `data` `ticket` `app-9`, `role` `change-ticket` and `sources` `app-3,app-4`

#### Scenario: Planned tickets recorded
- **WHEN** the planning of change `x` records `app-9.1` and `app-9.2`
- **THEN** the outbox holds `ChangePlanned` of `change:app:x` with `data` `epic` `app-9` and `tickets` `app-9.1,app-9.2`

#### Scenario: Publish fails
- **WHEN** the outbox cannot be written while the archive ticket of change `x` is created
- **THEN** the archive ticket exists and is recorded, and the log names the event that was not published

### Requirement: One subscriber records carries and each pass applies them
REQ-668: The subscriber `flag-propagation` SHALL record one request per target ticket in the `state.json` section `carries`. Each pass SHALL apply the requests through one policy before dispatch, drop a request once applied unless it is standing, drop it when its ticket is closed, and on a failure log `flags: <ticket> not carried: <why>; retried next pass` and keep it. A failure SHALL never stop the loop.

#### Scenario: Applied at the next pass
- **WHEN** `UnitCreated` of change ticket `app-9` is delivered
- **THEN** `carries` holds a request for `app:app-9`, and after the next pass it holds none

#### Scenario: bd fails
- **WHEN** applying the request of `app-9` fails because `bd` exits non-zero
- **THEN** the log has `flags: app-9 not carried: bd failed; retried next pass`, the request stays, and the pass after applies it

#### Scenario: Older state
- **WHEN** `state.json` has no `carries` and change `x` has an open recorded archive ticket `app-9.7`
- **THEN** the first pass adds a standing request for `app-9.7`

### Requirement: Priority is carried from the parent
REQ-669: A change ticket SHALL get the best priority of its batch's open candidates, a bug batch epic that of its members (2 when none is usable). Propose, plan and planned tickets SHALL be raised to the change ticket's priority. Archive, test-debt and resolution tickets SHALL get the change merge priority and be raised to it on every pass while open. A priority SHALL never be lowered; a value that is not an int 0 to 4 SHALL be ignored.

#### Scenario: P1 candidate
- **WHEN** batch `x` holds the open candidates `app-3` (P1) and `app-4` (P3)
- **THEN** its change ticket is created with priority 1, and its propose ticket with priority 1

#### Scenario: Planned tickets raised
- **WHEN** change ticket `app-9` has priority 1 and the planner created `app-9.1` with priority 2
- **THEN** after the next pass `app-9.1` has priority 1 and the log has `app-9.1: priority 2 -> 1 (from app-9)`

#### Scenario: Never lowered
- **WHEN** change ticket `app-9` has priority 3 and the plan ticket is created
- **THEN** the plan ticket has priority 1

#### Scenario: Archive ticket follows a later rise
- **WHEN** the open archive ticket of change `x` has priority 2 and the user sets epic `app-9` to priority 1
- **THEN** after the next pass the archive ticket has priority 1

#### Scenario: Resolution ticket of an expedited change
- **WHEN** change `x` has a resolution ticket with priority 2 and the user runs `orch expedite --change x`
- **THEN** after the next pass the resolution ticket has priority 0

### Requirement: The expedite mark is carried to the change ticket
REQ-670: When an open candidate of a batch has an expedite mark, the batch's change ticket SHALL get one ticket mark, placed right before the first such candidate's mark, with the log line `expedite: <candidate> -> change <ticket>`. A change ticket that has a mark SHALL get no second one. Tickets below the change ticket SHALL stay covered by the tree rule, without marks of their own.

#### Scenario: Expedited candidate
- **WHEN** the marks are `app-1`, `app-3`, and batch `x` with candidate `app-3` gets change ticket `app-9`
- **THEN** the marks are `app-1`, `app-9`, `app-3`, and the log has `expedite: app-3 -> change app-9`

#### Scenario: Already marked
- **WHEN** change ticket `app-9` already has a mark and its request is applied again
- **THEN** the marks are unchanged

### Requirement: The release flag is carried to the change ticket and the bug batch epic
REQ-671: A change ticket SHALL get `release_after_merge` = `true` when an open candidate of its batch carries the flag, and a bug batch epic when one of its members carries it, once, with the log line `<ticket>: release flag carried over from <id>`. Removing the flag from the source later SHALL NOT remove it from the target. In a repo without issue metadata the flag SHALL NOT be carried and the log SHALL say so.

#### Scenario: Flagged candidate
- **WHEN** the user ran `orch release after app-3` and batch `x` with `app-3` gets change ticket `app-9`
- **THEN** after the next pass `app-9` has `release_after_merge` = `true`, and the log has `app-9: release flag carried over from app-3`

#### Scenario: Release after the change merge
- **WHEN** `app-9` got the flag from `app-3` and change `x` merges into `develop`
- **THEN** a release run is requested after `app-9` is closed and names `app-9`

#### Scenario: Flagged bug
- **WHEN** bug batch `gate-output` gets epic `app-40` and member `app-30` carries the flag
- **THEN** after the next pass `app-40` has the flag

#### Scenario: Source flag removed later
- **WHEN** `app-9` got the flag from `app-3` and the user runs `orch release after app-3 --off`
- **THEN** `app-9` keeps the flag until the user runs `orch release after app-9 --off`

### Requirement: No carry is written inline
REQ-672: Outside the worker, no module SHALL define `_carry_expedite`, `merge_priority` or `raise_priority`, write `release_after_merge` except `orch release after`, write the expedite marks except `orch expedite`, `orch unexpedite` and the mark pruning, or pass an int literal as the priority of a ticket created at a site of REQ-667. A test in the gate SHALL check this on the source tree.

#### Scenario: Inline write found
- **WHEN** a module outside the worker passes the literal `3` as the priority of an archive ticket
- **THEN** the boundary test fails and names the module and line

#### Scenario: Tree is clean
- **WHEN** the gate runs on the tree of this change
- **THEN** the boundary test passes
