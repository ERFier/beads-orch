## MODIFIED Requirements

### Requirement: Change-level units have explicit states
REQ-609: A change-level record's unit state SHALL be its stored flow node (REQ-687). Its condition SHALL still be derived from its fields: `done`, then `merged`, `conflict`, `blocked`, `merge-pending`, `waiting-slot` and `open`. A Resolution SHALL be `open`, `resolving` or `handed-back`. Named transitions SHALL set the same stored fields as today's code. Only the flow engine's effects SHALL finish, file the archive of, start the merge of or reopen a record (REQ-688).

#### Scenario: State from stored fields
- **WHEN** a record has `"change_merge": "pending"` and `"conflict": ["a.py"]` without `conflict_ticket`
- **THEN** its condition is `conflict` and its Resolution is `open`

#### Scenario: Fallback to the human
- **WHEN** the resolution ticket of a change closes without a merge
- **THEN** the stored `conflict_ticket` is `""`, the Resolution is `handed-back`, and the epic gets `needs-human` as today

#### Scenario: Change merge finished
- **WHEN** the change merge of `db:openspec/changes/x` succeeds
- **THEN** the stored record has `"change_merge": "merged"`, `"done": true` and `"node": "done"`, and its condition is `done`

#### Scenario: Bug batch waits for a slot
- **WHEN** a bug batch is recorded while every change slot is taken
- **THEN** it is stored with `"slot": "waiting"` and `slot_since`, its condition is `waiting-slot`, and the slot grant removes both fields

### Requirement: Change records keep today's storage
REQ-611: The store SHALL keep the key forms and fields of the `specs` section and SHALL add only `version`, `schema` and `node` (also in the archive part) to a written entry; it SHALL store no `state` field. An entry without `version` and `schema` SHALL read as version 1 and schema 1. A written entry SHALL keep the stored form of every field the write did not change, and `integration_branch` SHALL stay write-once in the merge.

#### Scenario: State of an older orch
- **WHEN** orch starts on a `state.json` written by the previous release, with a change in conflict, a bug batch waiting for a slot and an open mini change
- **THEN** every record reads with its stored fields at version 1 and a derived node, and the first save changes no field except those the pass wrote, `version`, `schema` and `node`

#### Scenario: Integration branch never dropped
- **WHEN** one copy writes a record without having seen the `integration_branch` that another copy stored
- **THEN** the saved entry keeps the stored `integration_branch`
