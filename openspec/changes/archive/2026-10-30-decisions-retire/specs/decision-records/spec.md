## ADDED Requirements

### Requirement: orch decisions retire takes registered records out of the prompt
`orch decisions retire --repo <db> <id>... [--by <id>] --reason <text>` SHALL check every argument before any write and exit 2 naming an id that is not registered, already superseded or retired, or repeated, a `--by` id that is not registered, is superseded or retired, or is among the ids, or an empty reason. With `--by` it SHALL supersede the records as an architect's `supersedes` does. A retired record SHALL never be shown in a prompt.

#### Scenario: Retire without a replacement
- **WHEN** a human runs `orch decisions retire --repo app app-1a2 --reason "Repeats app-1b7"` and `app-1a2` is registered and `ok`
- **THEN** `orch decisions list --repo app` shows `app-1a2` as `retired`, and no prompt lists it

#### Scenario: Retire by a later decision
- **WHEN** a human runs `orch decisions retire --repo app app-1a2 app-1a3 --by app-1b7 --reason "Same rule"` and all three are registered
- **THEN** `app-1a2` and `app-1a3` have `superseded_by` `app-1b7`, `app-1b7` has a `supersedes` link to each, `orch decisions list` shows both as `superseded by app-1b7`, and no prompt lists them

#### Scenario: Id not eligible
- **WHEN** the ids are `app-1a2 app-999`, and `app-999` is not registered, or is already retired or superseded, or `app-1a2` is named twice
- **THEN** the command exits 2 naming the id, and neither the registry nor Beads changes

#### Scenario: Bad replacement
- **WHEN** `--by` names a record that is not registered, is superseded or retired, or is one of the ids
- **THEN** the command exits 2 naming it, and nothing is written

#### Scenario: Empty reason
- **WHEN** `--reason` holds only control characters and spaces
- **THEN** the command exits 2 with `decisions retire: --reason is empty`, and nothing is written

#### Scenario: Missing record
- **WHEN** a human retires `app-1a2`, which is registered and shows as `missing`
- **THEN** it is retired, and `orch decisions list` shows it as `retired`

#### Scenario: Inside an agent run
- **WHEN** an agent runs `orch decisions retire --repo app app-1a2 --reason x`
- **THEN** the command exits 2 with `orch decisions: dispatcher commands are not available inside an agent run`, before any state read or `bd` call

### Requirement: A retirement is recorded with its reason
The command SHALL set the entry field `retired` to the date and the reason, cleaned and cut to 200 characters, with or without `--by`, and SHALL add a Beads comment naming the reason to each record. It SHALL NOT close, reopen, relabel or edit a record. A failing comment or link SHALL print a warning and keep the entry. At load, a `retired` value other than null or an object with a valid date and a reason of 1 to 200 characters SHALL drop the entry.

#### Scenario: Reason recorded
- **WHEN** a human retires `app-1a2` with `--by app-1b7 --reason "Same rule"`
- **THEN** its entry has `retired` with today's date and the reason `Same rule`, and `app-1a2` has the comment `Superseded by app-1b7 (orch decisions retire): Same rule`

#### Scenario: Closed record stays closed
- **WHEN** a human retires the closed record `app-1a2`
- **THEN** `app-1a2` is still closed, keeps its labels, title and description, and its digest still matches

#### Scenario: Hostile reason
- **WHEN** the reason is `-x` followed by an ESC character and `$(rm -rf ~)`
- **THEN** the stored reason has no ESC, the comment starts with `Retired (orch decisions retire):`, and no command runs

#### Scenario: Comment fails
- **WHEN** `bd comments add` fails for `app-1a2`
- **THEN** stderr has `decisions retire: app-1a2: comment not written: <Type>`, the entry keeps `retired`, and the command exits 0

#### Scenario: Bad retired field
- **WHEN** `state.json` holds an entry whose `retired` is a string
- **THEN** the entry is dropped at load with a log line, and the other entries load

#### Scenario: Replacement removed later
- **WHEN** `app-1a2` was retired `--by app-1b7`, and the change of `app-1b7` is dropped without a change merge
- **THEN** `app-1a2` has no `superseded_by`, shows as `retired`, and no prompt lists it

## MODIFIED Requirements

### Requirement: orch decisions list and accept show and vouch for records
`orch decisions list --repo <db>` SHALL print each registered record with its id, date, ADR, scope, state (`ok`, `changed`, `missing`, `superseded by <id>`, `retired`) and title. `orch decisions accept --repo <db> <id>...` SHALL register existing `decision` records with their current digest and scope `base`, and SHALL exit 2 naming an id that is not of type `decision` or already registered.

#### Scenario: List
- **WHEN** `app` has one registered record and one whose text changed
- **THEN** `orch decisions list --repo app` prints both, one `ok` and one `changed`

#### Scenario: List a retired record
- **WHEN** `app` has one registered record retired without `--by`
- **THEN** `orch decisions list --repo app` prints it with the state `retired`

#### Scenario: Accept after a lost state
- **WHEN** `state.json` was replaced and a human runs `orch decisions accept --repo app app-1a2`
- **THEN** `app-1a2` is registered again and the next prompt lists it

#### Scenario: Accept a task
- **WHEN** a human runs `orch decisions accept --repo app app-3`, a ticket of type `task`
- **THEN** the command exits 2 naming `app-3` and registers nothing
