# bug-triage Specification

## Purpose
TBD - created by archiving change bug-batches. Update Purpose after archive.

## Requirements

### Requirement: The ranking input lists open bugs and untriaged backlog tickets
The ranking input SHALL hold `bugs`: one row per open, non-epic, unheld non-candidate ticket with no parent and no plan record that is of type `bug` with a `role:` label, or carries `backlog` without one. A row SHALL hold id, db, title, priority, type, role, labels, origin, `text_chars`, a `summary` of at most 300 characters and the `Files:` and `Affects:` entries, never notes, and SHALL cost no `bd` call beyond `bd list --all` (REQ-499).

#### Scenario: Bug with a role
- **WHEN** `x-7` is open, of type `bug`, labelled `role:worker`, has no parent, and its description has `Files: src/a.py` and 2 000 characters
- **THEN** the input's `bugs` has a row for `x-7` with role `worker`, files `["src/a.py"]`, a `summary` of at most 300 characters, and no `notes` field

#### Scenario: Untriaged backlog ticket
- **WHEN** `x-8` is open, labelled `backlog`, has no `role:` label, and its description contains `Found while working on x-2.`
- **THEN** its row has role null and origin `agent`

#### Scenario: Human-filed bug
- **WHEN** `x-9` is open, of type `bug`, labelled `role:worker`, and carries no `backlog` label
- **THEN** its row has origin `human`

#### Scenario: Ticket of a change
- **WHEN** the bug `x-5.3` lies below a change epic, or a plan record lists it
- **THEN** no row for it is in `bugs`

#### Scenario: No extra bd calls
- **WHEN** the input is built for one repo with 12 open bugs
- **THEN** orch reads the repo with one `bd list --all` call and makes no `bd show` call for a bug

### Requirement: Bug rows stay within the input budget
orch SHALL keep at most 80 bug rows in priority, id and database order and list the rest in `omitted_bugs` by id, db and a title of at most 80 characters. When the input exceeds its size limit, orch SHALL move bug rows to `omitted_bugs` before it drops any candidate (REQ-500).

#### Scenario: More bugs than the cap
- **WHEN** 95 bug rows qualify
- **THEN** `bugs` holds the first 80 in priority order and `omitted_bugs` the other 15

#### Scenario: Input too large
- **WHEN** the input with every bug row exceeds the size limit
- **THEN** bug rows move to `omitted_bugs` until it fits or none is left, and only then is a candidate dropped

### Requirement: The ranking result can batch and triage bugs
A ranking result MAY hold `bug_batches` (name, 2 to 10 bugs of one db, reason), `bugs` on a batch (at most 10, of the batch's db), `triage` (id, verdict `design-sized`, reason) and `overlaps` (id, with, reason). orch SHALL accept only bug ids of the input, with a role for batches, each at most once across batches, names unique with `batches`, and SHALL drop the rest with a log line (REQ-501).

#### Scenario: Bug batch stored
- **WHEN** a result has the bug batch `gate-bugs` with `x-7` and `x-9`, both bug rows with a role
- **THEN** orch stores it and `orch candidates` shows it under the key `bugs:gate-bugs`

#### Scenario: Roleless bug in a batch
- **WHEN** a bug batch names `x-8`, a backlog row without a role, and two bugs with a role
- **THEN** `x-8` is dropped from the batch, the drop is logged, and the batch keeps the other two

#### Scenario: Batch across repos
- **WHEN** a bug batch names one bug of database `a` and one of database `b`
- **THEN** the bug batch is dropped and the drop is logged

#### Scenario: Bug named twice
- **WHEN** `x-7` is in the bug batch `gate-bugs` and in the `bugs` of the change batch `doctor`
- **THEN** only its first place in result order keeps it, and the second is logged as dropped

#### Scenario: Unknown verdict
- **WHEN** a `triage` entry has verdict `urgent`
- **THEN** the entry is dropped and the drop is logged

### Requirement: Bug batches and verdicts are shown and applied by autonomy and origin
`orch candidates` SHALL show bug batches (key `bugs:<name>`), triage verdicts (key `tr:<n>`) and overlaps (no key), and `--json` the lists `bug_batches`, `triage` and `overlaps`. At autonomy 0 orch SHALL apply none, at 1 only by `orch candidates accept`, at 2 and 3 by itself when every ticket they name has origin `agent`; any other SHALL wait for `accept` (REQ-502).

#### Scenario: Level 0
- **WHEN** `autonomy = 0` and a ranking returns a bug batch and a verdict
- **THEN** no ticket in Beads changes

#### Scenario: Agent-filed tickets at level 2
- **WHEN** `autonomy = 2` and a ranking returns the verdict `tr:0` for the agent-filed `x-8`
- **THEN** orch applies it after storing the ranking, without `accept`

#### Scenario: Human-filed ticket at level 3
- **WHEN** `autonomy = 3` and a ranking returns a bug batch holding the human-filed `x-9`
- **THEN** the batch is not applied until `orch candidates accept bugs:<name>`

#### Scenario: Overlap shown only
- **WHEN** a ranking returns an overlap of `x-7` with the candidate `x-3`
- **THEN** `orch candidates` shows it, it has no accept key, and no ticket changes

### Requirement: A design-sized verdict turns the ticket into a candidate
Applying `tr:<n>` SHALL re-check that the ticket is open, unheld, has no parent, is in no plan record and was not started, else skip with a log line. It SHALL then append the note `Triaged as design-sized by candidate ranking <tid>: <reason>`, remove its `role:` and `backlog` labels, add `openspec-candidate`, and set priority 1 only for origin `agent`. A repeat SHALL change nothing (REQ-503).

#### Scenario: Agent-filed bug converted
- **WHEN** `tr:0` for the agent-filed `x-8` with priority 4 is applied
- **THEN** `x-8` has `openspec-candidate`, no `role:` or `backlog` label, priority 1, and the triage note

#### Scenario: Human-filed bug accepted
- **WHEN** `orch candidates accept tr:1` applies the verdict for the human-filed `x-9` with priority 2
- **THEN** `x-9` is a candidate with priority 2

#### Scenario: Started meanwhile
- **WHEN** `x-8` got a branch after the ranking and `tr:0` is applied
- **THEN** nothing changes and the log names `x-8`

#### Scenario: Applied twice
- **WHEN** `tr:0` is applied a second time
- **THEN** no `bd` write happens and the notes hold the triage note once

#### Scenario: No role label added
- **WHEN** any triage or bug batch is applied
- **THEN** no `bd` call from the ranking adds a `role:` label

### Requirement: Backlog findings record files and affected contracts
`orch backlog` (`--file`, repeatable, and `--affects`) and `orch-agent backlog` (JSON `files` and `affects`) SHALL accept at most 20 repo-relative paths and a subset of `adr`, `architecture`, `setting` and `contract`, and write them as `Files:` and `Affects:` lines. An absolute path, a `..` segment or an unknown word SHALL exit 2 naming the field. Without them the ticket SHALL be as today (REQ-504).

#### Scenario: Finding with files
- **WHEN** an agent runs `orch-agent backlog` with `files` `["src/beads_orch/gitops.py"]` and `affects` `["setting"]`
- **THEN** the new ticket's description has `Files: src/beads_orch/gitops.py` and `Affects: setting`

#### Scenario: Bad path
- **WHEN** `orch backlog --file ../x.py` runs
- **THEN** it exits 2 naming `files`, and no ticket is created

#### Scenario: Old form
- **WHEN** `orch backlog --from x-2 --title T --details D` runs without the new options
- **THEN** the description is the same as before this change
