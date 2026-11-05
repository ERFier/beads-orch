# change-slots Specification

## Purpose
TBD - created by archiving change work-limits. Update Purpose after archive.

## Requirements

### Requirement: Change slots count every unit with its own merge into the base branch
In a repo with `[repos.<db>.pipeline]`, a unit SHALL hold a change slot until its plan record is `done` or its change ticket or epic is closed: a change the `plan` step planned, a bug batch record not marked waiting, and a mini change record. A ticket in no plan record and a change planned with `orch plan` SHALL hold none. The `plan` step, early runs, `orch pipeline` and `orch status` SHALL use this one count. (REQ-571)

#### Scenario: All kinds counted
- **WHEN** repo `app` has `max_changes = 3`, change `y` is in flight, bug batch record `bug-batch/gate-output` holds a slot, and mini change record `replan/app-7` is open
- **THEN** the count of `app` is 3, and a run that reaches `plan` for change `z` waits with `waiting for a change slot: 3 of 3 in flight (y, bugs-gate-output, replan-app-7)`

#### Scenario: Single ticket takes no slot
- **WHEN** `max_changes = 1`, change `y` is in flight, and P1 bug `app-9` in no plan record is ready
- **THEN** the dispatcher starts `app-9` under the WIP limit as before, and the count of `app` stays 1

#### Scenario: Mini change frees its slot
- **WHEN** mini change `replan/app-7` holds a slot and `app-7` merges into the base branch, so its record is `done`
- **THEN** at the next pass the count no longer includes `replan-app-7`

#### Scenario: Repo without a pipeline
- **WHEN** repo `lib` has no `[repos.lib.pipeline]` table and orch applies `bugs:docs-fixes`
- **THEN** the members start without waiting for a slot, and `orch status` prints no `Changes in flight:` line for `lib`

#### Scenario: Older state
- **WHEN** `state.json` holds an open bug batch record without a `slot` field
- **THEN** the state loads and the record holds a slot

### Requirement: A free change slot goes by priority
When a change slot is free, orch SHALL give it to the waiting unit with the best priority, then the earliest wait start. Waiting units are a `plan` step that waits for a slot (priority: the best of its batch's open candidates) and a bug batch record that waits (priority: its epic's). A `plan` step SHALL also wait while a waiting bug batch ranks before it. A priority that is not an int 0 to 4 SHALL count as 2. (REQ-572)

#### Scenario: P1 bug batch before a P2 change batch
- **WHEN** `max_changes = 1`, change `y` is in flight, the `plan` step of P2 batch `z` waits, bug batch `gate-output` with a P1 epic waits since later, and `y` merges
- **THEN** at the next pass `gate-output` gets the slot with the log line `bug-batch/gate-output: change slot granted (1 of 1)`, and `plan` of `z` waits with `waiting for a change slot: 1 of 1 in flight (bugs-gate-output)`

#### Scenario: Same priority, earlier wait first
- **WHEN** the `plan` step of P1 batch `z` waits since before bug batch `gate-output` with a P1 epic, and a slot frees
- **THEN** `z` is planned, and `gate-output` keeps waiting

#### Scenario: Change batch before a lower bug batch
- **WHEN** the `plan` step of P1 batch `z` and bug batch `docs-fixes` with a P3 epic wait, and a slot frees
- **THEN** `z` is planned, and `docs-fixes` keeps waiting

### Requirement: A bug batch waits for a change slot
When orch applies `bugs:<name>` while the units of the repo fill `max_changes`, it SHALL still create or reuse the epic, move the members and record the plan record, with `"slot": "waiting"` and `slot_since`. While the record waits, the dispatcher SHALL NOT start its members, and `orch queue --all` SHALL list them with the reason code `change-slot` and `waiting for a change slot: <n> of <max>`. A grant SHALL remove both fields. (REQ-573)

#### Scenario: Batch applied while the slots are full
- **WHEN** `max_changes = 1`, change `y` is in flight, and the ranking result applies `bugs:gate-output` with members `app-30` and `app-31`
- **THEN** the epic `Bug batch gate-output` holds both members, the record has `"slot": "waiting"`, and neither member starts

#### Scenario: Members in the queue
- **WHEN** the record of `bugs:gate-output` waits and `y` is in flight with `max_changes = 1`
- **THEN** `orch queue --all` lists `app-30` with `waiting for a change slot: 1 of 1`, and `--json` gives the reason `change-slot`

#### Scenario: Batch granted
- **WHEN** the record of `bugs:gate-output` waits and gets a slot
- **THEN** the record has neither `slot` nor `slot_since`, and the members build on `fix/bugs-gate-output` as before

### Requirement: A mini change never waits for a change slot
A mini change SHALL take a change slot when its record opens, also when the units already fill `max_changes`, because it continues a ticket that has run. Its sub-tickets SHALL start as before. In a repo with a pipeline, the open log line SHALL name the count, as in `<tid>: sub-tickets build on <branch> (mini change, change slot <n> of <max>)`. While the count is at or over `max_changes`, no waiting unit SHALL get a slot. (REQ-574)

#### Scenario: Replan over the limit
- **WHEN** `max_changes = 3`, three units hold slots, and a completed replan of `app-7` opens `replan/app-7`
- **THEN** the log has `app-7: sub-tickets build on fix/replan-app-7 (mini change, change slot 4 of 3)`, and its sub-tickets start as before

#### Scenario: Over the limit holds new units
- **WHEN** four units hold slots with `max_changes = 3`, a `plan` step waits, and one unit merges
- **THEN** the `plan` step keeps waiting with `waiting for a change slot: 3 of 3 in flight (...)`

### Requirement: Expedited units do not wait for a change slot
A unit that an expedite mark covers SHALL take a change slot at once, also over `max_changes`, and SHALL count for the units after it: a `plan` step whose batch has an expedited candidate or whose change has a change mark, and a bug batch whose epic or member a mark covers, also when the mark is set while it waits. The WIP hold, job slots, gate slots and the merge queue SHALL treat it as before. (REQ-575)

#### Scenario: Expedited batch plans over the limit
- **WHEN** `max_changes = 1`, change `y` is in flight, and the `plan` step of batch `x` with expedited candidate `c-1` runs
- **THEN** `x` is planned and in flight, and the count of the repo is 2 of 1

#### Scenario: Mark set while a bug batch waits
- **WHEN** the record of `bugs:gate-output` waits and the user runs `orch expedite app-30` on a member
- **THEN** at the next pass the record gets a slot over the limit, and its members start

#### Scenario: Expedited unit counts for later units
- **WHEN** `max_changes = 1`, `y` merged, and expedited change `x` holds the only slot
- **THEN** a waiting `plan` step of batch `z` keeps waiting with `waiting for a change slot: 1 of 1 in flight (x)`
