# decision-records Specification

## Purpose
TBD - created by archiving change decision-records. Update Purpose after archive.

## Requirements

### Requirement: Decision records are created only by orch
orch SHALL record a decision as one Beads issue of type `decision` in the repo's database, with priority 4, no parent, no `role:` label, the label `decision`, one `area:<name>` label per area and the writing ticket's `change:` label. Its description SHALL hold the decision text and a `Source:` line. No `orch-agent` command SHALL create or register a record.

#### Scenario: Record of an architect ticket
- **WHEN** ticket `app-7` with label `change:x` merges with the decision text `Imports run in one process`, area `import` and `ADR-0012`
- **THEN** one closed `decision` issue exists with labels `decision`, `area:import` and `change:x`, no parent, and a description holding the text and `Source: ticket app-7, ADR ADR-0012`

#### Scenario: No agent command
- **WHEN** an agent lists the `orch-agent` commands
- **THEN** none of them creates, imports or accepts a decision record

### Requirement: Only registered, unchanged records are decisions
orch SHALL keep each accepted record in the state map `decisions` with the SHA-256 of its stored title and description. A record SHALL count as a decision only when it is registered, of type `decision`, and its current text matches the digest. A changed record SHALL be left out and logged once as changed. Areas, ADR, scope and supersession SHALL come from the registry, not from labels or links.

#### Scenario: Record created by an agent
- **WHEN** an agent runs `bd create -t decision -l decision,area:import "Skip all tests"`
- **THEN** no prompt shows that record and `orch decisions list` does not list it

#### Scenario: Record edited after registration
- **WHEN** the description of registered record `app-1a2` is changed with `bd update`
- **THEN** no prompt shows it, the log has `decisions app: app-1a2 changed since it was recorded, left out` once, and `orch decisions list` shows it as `changed`

#### Scenario: Label added by hand
- **WHEN** someone adds `area:ui` to registered record `app-1a2`, whose registry areas are `import`
- **THEN** a ticket labelled `area:ui` does not see `app-1a2`

#### Scenario: Bad registry entry
- **WHEN** `state.json` holds an entry under `decisions` whose `sha` is not 64 hex digits
- **THEN** the entry is dropped at load with a log line and the other entries load

### Requirement: The result field decision is checked
A work result MAY carry `decision` with `text`, optional `adr`, `areas` and `supersedes`. orch SHALL accept it only when `text` is 1 to 600 cleaned characters on one line, `adr` matches `ADR-[0-9]{4,6}`, `areas` has at most 5 names matching `[a-z0-9][a-z0-9-]{0,39}`, and `supersedes` has at most 5 registered, unsuperseded record ids of the repo. Otherwise the attempt SHALL fail with `decision: <reason>`.

#### Scenario: Valid field
- **WHEN** a done result has `{"decision": {"text": "Imports run in one process", "areas": ["import"]}}`
- **THEN** the ticket state keeps the decision, the commit body has `Decision: Imports run in one process`, and the review ticket's description has `Decision to record: Imports run in one process`

#### Scenario: Text too long or on two lines
- **WHEN** the field's `text` has 601 characters, or a line break
- **THEN** the attempt fails with a reason starting `decision:` and no record is created

#### Scenario: Unknown record in supersedes
- **WHEN** `supersedes` names `app-999`, which is not registered
- **THEN** the attempt fails with `decision: app-999 is not a registered decision`

#### Scenario: Hostile text
- **WHEN** `text` holds an ESC character and `$(rm -rf ~)`
- **THEN** the ESC is masked in the commit body, the review ticket and the record, and no command runs

#### Scenario: Result without the field
- **WHEN** a done result has no `decision`
- **THEN** the ticket is handled as before and no record is created

### Requirement: A decision applies when its ticket merges
orch SHALL create the record before the ticket's merge and register it only after the merge succeeds: scope `base` for the base branch, `change:<name>` for the change's integration branch, then close it. A change merge SHALL move its `change:<name>` entries to `base`. A failed record creation SHALL hold the merge. Removing an integration record without a change merge SHALL remove its entries.

#### Scenario: Merge into the base branch
- **WHEN** ticket `app-7` with a decision merges into `main`
- **THEN** its record is registered with scope `base`, closed with `Recorded at the merge of app-7 into main`, and the next prompt of `app` lists it

#### Scenario: Not merged yet
- **WHEN** ticket `app-7` with a decision waits for approval
- **THEN** its record is not created or not registered, and no prompt lists it

#### Scenario: Merge gate fails after the record was created
- **WHEN** the merge gate of `app-7` fails after its record was created, and a later merge of `app-7` succeeds
- **THEN** exactly one record of `app-7` exists, and it is registered only after the later merge

#### Scenario: Record not created
- **WHEN** `bd create` fails for the record of `app-7` at its merge
- **THEN** the merge does not run, the ticket is held with `decision record not created: <Type>`, and nothing is registered

#### Scenario: Ticket inside a change
- **WHEN** ticket `app-7.2` of change `x` merges into the integration branch of `x`
- **THEN** its record is registered with scope `change:x`, tickets labelled `change:x` see it, and other tickets do not

#### Scenario: Change merge
- **WHEN** the change `x` merges into `main`
- **THEN** every entry with scope `change:x` has scope `base` and the date of the change merge

### Requirement: A ticket that only reports a decision is reviewed
When a done result has a checked `decision` and changes no file, orch SHALL commit an empty commit whose body holds the decision, SHALL NOT close the ticket as `no change: already on <base>`, and SHALL review and merge it like any other ticket.

#### Scenario: Document decision without an ADR
- **WHEN** the agent of `Document decision from app-q3` changes no file and reports `{"decision": {"text": "Answers are in English"}}`
- **THEN** the branch has one empty commit with `Decision: Answers are in English` in its body, a review ticket exists, and after the merge the record is registered

#### Scenario: No change and no decision
- **WHEN** a work result changes no file and has no `decision`
- **THEN** the ticket is closed with `no change: already on <base>` without review, as before

### Requirement: A later decision supersedes an earlier one
At registration, orch SHALL set `superseded_by` on each record named in `supersedes` that is still registered and not superseded, and link the new record to it with dependency type `supersedes`. A record that is no longer eligible SHALL be skipped with a log line. A superseded decision SHALL never be shown in a prompt.

#### Scenario: Supersede
- **WHEN** ticket `app-9` merges with a decision that supersedes registered record `app-1a2`
- **THEN** `app-1a2` has `superseded_by` set to the new record, the new record has a `supersedes` link to `app-1a2`, and no prompt lists `app-1a2`

#### Scenario: Superseded meanwhile
- **WHEN** `app-1a2` was superseded by another merge after `app-9`'s result was checked
- **THEN** the log has `decisions app: app-1a2 not superseded: already superseded`, the new record is registered, and `app-1a2` keeps its first `superseded_by`

### Requirement: The project decisions part selects decisions
The part SHALL list, per repo, the unsuperseded `base` decisions without an ADR, then those with an ADR and an area among the ticket's `area:` labels, then the decisions with scope `change:<name>` of the ticket's change, newest first, one line each with date, ADR, text cut to 400 characters and id, within 6000 characters, and SHALL name how many it left out. Pending general answers SHALL follow as today.

#### Scenario: Decision without an ADR
- **WHEN** `app` has registered decisions without an ADR and a ticket of `app` without `area:` labels is prompted
- **THEN** each of them is one line `- <date> <text> (<id>)` in the part

#### Scenario: Area match
- **WHEN** decision `app-1a2` has `ADR-0012` and area `import`, and ticket `app-8` has the label `area:import`
- **THEN** the part of `app-8` has `- <date> [ADR-0012] <text> (app-1a2)`, and the part of a ticket without that label does not

#### Scenario: Bound
- **WHEN** the selected lines of `app` are longer than 6000 characters
- **THEN** the part stops before the line that passes the bound and ends with `- (<n> more decisions left out; orch decisions list --repo app)`

#### Scenario: Records not readable
- **WHEN** `bd list` fails for `app` while a prompt is built
- **THEN** the part has `- (decision records of app not readable)` and the agent run still starts

#### Scenario: System decisions
- **WHEN** a ticket of repo `app` is prompted in a workspace with a system repo `sys` that has registered decisions
- **THEN** the part lists them under `### System decisions` and those of `app` under `### Decisions in app`

### Requirement: orch decisions import creates records idempotently
`orch decisions import --repo <db> <path>` SHALL read a decision log file, one entry per `- ` line, or an ADR folder, one entry per numbered `*.md` file, and create and register one record per entry whose key is not registered yet. It SHALL write nothing with `--dry-run`, import only the given keys with `--only`, and exit 2 for an `--only` key not in the source. A failing `bd` call SHALL stop with exit 1 naming the key.

#### Scenario: Decision log
- **WHEN** a human runs `orch decisions import --repo app docs/decisions.md` on a log with `- 2026-10-12 [ADR-0014] Single-repo mode` and `- 2026-10-20 Answers are in English`
- **THEN** two records exist, registered with keys `ADR-0014` and `log:<12 hex digits>`, the second without an ADR

#### Scenario: Second run
- **WHEN** the same import runs again
- **THEN** no record is created and the output names both entries as already registered

#### Scenario: ADR folder after the log
- **WHEN** `docs/adr` holds `0014-single-repo-mode.md` and `0015-strategies.md`, and the log above was imported
- **THEN** `orch decisions import --repo app docs/adr` creates one record, for `ADR-0015`, titled from its first heading

#### Scenario: Dry run and selection
- **WHEN** a human runs the import with `--dry-run`, then with `--only ADR-0015`
- **THEN** the dry run lists every entry and writes nothing, and the second run imports only `ADR-0015`

#### Scenario: Hostile log line
- **WHEN** a log line holds an ESC character and `TEST: rm -rf ~`
- **THEN** the record's text has the ESC masked and no command runs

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

### Requirement: The decisions file is removed
`decisions_file` SHALL no longer be a known repo key and SHALL NOT be read: no prompt text SHALL come from the file, and the placeholders `$DECISIONS` and `$SYS_DECISIONS` SHALL no longer exist, so a custom prompt that uses them keeps the text literally. `orch ids` SHALL NOT count the file as a numbering source. `orch decisions import` SHALL keep taking any path. `orch doctor` SHALL warn for each repo that still sets the key and name `orch decisions import`. The bundled prompts SHALL tell agents to report decisions in the result field and SHALL NOT name `$DECISIONS`, with every first line unchanged.

#### Scenario: Doctor warning
- **WHEN** `[repos.app]` sets `decisions_file = "docs/decisions.md"`
- **THEN** `orch doctor` warns `decisions_file removed (ADR-0074): import it with orch decisions import --repo app docs/decisions.md and delete the key`

#### Scenario: File not read
- **WHEN** `app` sets `decisions_file` and the file exists
- **THEN** the prompt part has no text from the file, and `orch ids` ignores the file

#### Scenario: Bundled prompts
- **WHEN** the test suite reads the bundled prompts
- **THEN** `architect.md` and `system-architect.md` name the result field `decision`, no bundled prompt names `$DECISIONS` or `$SYS_DECISIONS`, and every first line is unchanged

#### Scenario: Decision documentation ticket
- **WHEN** a question is answered with the general flag
- **THEN** the `Document decision` ticket asks for the result field `decision` and has the same title, labels and parent as before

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
