## ADDED Requirements

### Requirement: A replan inside a unit takes no slot of its own
REQ-771: A replan of a ticket that has a parent or is in a plan record SHALL open no plan record and SHALL NOT change the count of REQ-571; its new tickets SHALL belong to the unit of the replanned ticket. A mini change SHALL open only after a completed replan of a ticket with no parent and no plan record.

#### Scenario: Replan inside a change
- **WHEN** `max_changes = 3`, three units hold slots, and ticket `app-5.2` of change `y` is replanned into two sub-tickets
- **THEN** the count of `app` stays 3, no `replan/app-5.2` record exists, and the sub-tickets build on `y`'s integration branch

#### Scenario: Replan of a member of a bug batch record
- **WHEN** member `app-30` of the open record `bugs:gate-output` is replanned
- **THEN** the count of `app` is unchanged

#### Scenario: Replan of a top-level ticket
- **WHEN** repo `lib` has no single intake and top-level ticket `lib-7` is replanned
- **THEN** mini change `replan/lib-7` opens and takes a slot as before (REQ-574)

## MODIFIED Requirements

### Requirement: Expedited units do not wait for a change slot
A unit that an expedite mark covers (a `plan` step whose batch has an expedited candidate or whose change has a change mark, a bug batch whose epic or member a mark covers, also when marked while waiting) SHALL take a free slot, else the reserved slot when no other expedited unit holds it, so the limit is `max_changes + 1`; else it SHALL wait first in line. It SHALL count for later units. Job slots, gate slots and the merge queue SHALL put it first without preemption. (REQ-575)

#### Scenario: Expedited batch plans over the limit
- **WHEN** `max_changes = 1`, change `y` is in flight, and the `plan` step of batch `x` with expedited candidate `c-1` runs
- **THEN** `x` is planned and in flight in the reserved slot, and the count of the repo is 2 of 1+1

#### Scenario: Mark set while a bug batch waits
- **WHEN** the record of `bugs:gate-output` waits, no expedited unit is in flight, and the user runs `orch expedite app-30` on a member
- **THEN** at the next pass the record gets the reserved slot, and its members start

#### Scenario: Expedited unit counts for later units
- **WHEN** `max_changes = 1`, `y` merged, and expedited change `x` holds the only slot
- **THEN** a waiting `plan` step of batch `z` keeps waiting with `waiting for a change slot: 1 of 1 in flight (x)`

#### Scenario: Second expedited unit waits
- **WHEN** `max_changes = 1`, change `y` holds the normal slot, expedited change `x` holds the reserved slot, and the `plan` step of batch `w` with an expedited candidate runs
- **THEN** `w` waits with `waiting for a change slot: 2 of 1+1 in flight (y, x)`, and when `y` or `x` merges, `w` gets the freed slot before any other waiting unit

#### Scenario: Gate queue
- **WHEN** `max_gates = 1`, a gate runs, and an expedited ticket and a P0 ticket outside the expedited tree wait for a gate slot
- **THEN** the running gate is not stopped, and the expedited ticket's gate starts next
