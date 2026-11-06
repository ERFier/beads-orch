# unit-records Specification

## Purpose
TBD - created by archiving change unit-records-tickets. Update Purpose after archive.

## Requirements

### Requirement: Ticket and review records are typed
REQ-587: orch SHALL read the state of a ticket or review unit as a frozen `TicketRecord` or `ReviewRecord` with a typed field for every field it uses, and keep every other stored field in `extra`. A stored field of the wrong type SHALL be read as its default and logged once as `state: <key> <field> malformed (<type>); read as default`.

#### Scenario: Known fields typed
- **WHEN** the entry `db:t` has `"attempts": 2` and `"branch": "feature/t-x"`
- **THEN** the record of `t` has `attempts == 2` and `branch == "feature/t-x"`, and setting a field on it raises

#### Scenario: Unknown field kept
- **WHEN** the entry `db:t` has a field `future` that orch does not know and the record is written back
- **THEN** the written entry still has `future` with the same value

#### Scenario: Malformed field
- **WHEN** the entry `db:t` has `"attempts": "3"`
- **THEN** the record has `attempts == 0`, the log has `state: db:t attempts malformed (str); read as default` once, and the pass goes on

### Requirement: One repository reads and writes ticket and review records
REQ-588: orch SHALL read and write ticket and review records only through the repository over the pass's state. Reading a ticket with `ticket` SHALL create the default entry and its `index` entry when they are missing, as today; `get` SHALL read without creating. The Beads orch record SHALL still be written after the state save and read back under the checks of ADR-0081.

#### Scenario: Missing ticket created
- **WHEN** `ticket(db, t)` is called on a state without `db:t`
- **THEN** `tickets["db:t"]` holds the default entry (counters 0, empty history, no findings, no branch) and `index["t"] == "db"`

#### Scenario: Read without creating
- **WHEN** `get(db, t)` is called on a state without `db:t`
- **THEN** it returns nothing and the state is unchanged

#### Scenario: Attempt recorded in Beads
- **WHEN** orch counts an attempt on ticket `t` through the repository and saves the state
- **THEN** `bd show t --json` has `metadata.orch` with `"v": 1` and the new `attempts`

### Requirement: A record's version grows by one with every write
REQ-589: Each write of a record SHALL store `version` one more than the record it replaces, and a write based on an older version SHALL be refused with `StaleRecord`. When a state save finds that the saving copy and the disk both moved a record's version, it SHALL store the disk version plus the copy's own advances.

#### Scenario: Write advances the version
- **WHEN** a record at version 4 is changed with `evolve` and written
- **THEN** the stored entry has `version` 5

#### Scenario: Stale write refused
- **WHEN** two writes are both based on the record at version 4
- **THEN** the first stores version 5 and the second raises `StaleRecord` and changes nothing

#### Scenario: Parallel saves count both writes
- **WHEN** two copies loaded at version 4 write the ticket once each, with different fields, and both save
- **THEN** `state.json` has `version` 6 and the changed fields of both copies

### Requirement: Records keep today's storage
REQ-590: The store SHALL keep the sections `tickets`, `reviews`, `pending_reviews` and `index` of `state.json` with their keys and fields, and SHALL add only `version` and `schema` to a written ticket entry. An entry without them SHALL read as version 1 and schema 1. The Beads orch record SHALL keep `"v": 1` and its fields.

#### Scenario: State of an older orch
- **WHEN** orch starts on a `state.json` written by the previous release, with tickets, reviews and a pending review
- **THEN** every record reads with its stored fields at version 1, and the first save changes no field except those the pass wrote, `version` and `schema`

#### Scenario: Beads record unchanged
- **WHEN** the state of ticket `t` is saved after a write through the repository
- **THEN** `metadata.orch` of `t` has the same keys as before the change, and no `version` or `schema`

### Requirement: Review records and pending review requests go through the repository
REQ-591: orch SHALL link a review to its ticket, find it and unlink it, and record and clear a pending review request, only through the repository. A review without a local mapping SHALL use the Beads fallback of REQ-412 and then be linked. Crash recovery SHALL adopt a pending review with today's matching rules and order of saves.

#### Scenario: Review linked
- **WHEN** orch creates review `t.2` for ticket `t`
- **THEN** `review(db, t.2)` has `review_of == "t"`, the review has its own entry, and the pending request of `t` is cleared after `awaiting-review` is written

#### Scenario: Mapping from Beads
- **WHEN** review `t.3` has no local mapping and its Beads record has `"review_of": "t"`, which orch would have requested
- **THEN** orch links `t.3` to `t` through the repository and processes the review for `t`

#### Scenario: Interrupted review adopted
- **WHEN** a run was killed after `bd create` of review `t.2` and before its mapping was saved
- **THEN** the next start links `t.2` to `t`, writes `awaiting-review`, clears the pending request and logs `recovered interrupted run: t, adopted review t.2`

### Requirement: No module reads or writes ticket state by key
REQ-592: `state.tstate` SHALL not exist, and no module of `src/beads_orch` other than `state.py`, `shared.py` and `store/tickets.py` SHALL read or write the state sections `tickets`, `reviews`, `pending_reviews` or `index` by key. A test in the gate SHALL check this for every module.

#### Scenario: Raw access found
- **WHEN** a module outside the three contains `s["reviews"][k] = tid` or `state.get("tickets")`
- **THEN** the boundary test fails and names the module and line

#### Scenario: Change record member map allowed
- **WHEN** a module reads `rec.get("tickets")` from a change record
- **THEN** the boundary test does not flag it

#### Scenario: No tstate
- **WHEN** any module of `src/beads_orch` defines, imports or calls `tstate`
- **THEN** the boundary test fails
