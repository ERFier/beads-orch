## ADDED Requirements

### Requirement: In a single-intake repo every bug row ends in a batch
REQ-765: After validating the bug step, orch SHALL make a single-bug batch for each bug row of a single-intake repo that is in no fold, no bug batch and not in `omitted_bugs`, named `bug-<n>` with `n` the row's position in the bug input, never built from an id, with the reason `not grouped by the bug step`. A `triage` verdict for such a row SHALL be dropped with one log line.

#### Scenario: Ungrouped bug
- **WHEN** repo `app` has single intake, the bug input holds `x-7` in position 2, and the bug step neither folds nor batches it
- **THEN** the stored ranking has the bug batch `bug-2` with `x-7` and the reason `not grouped by the bug step`

#### Scenario: Design-sized verdict dropped
- **WHEN** repo `app` has single intake and the bug step returns `triage` `design-sized` for `x-8`
- **THEN** the verdict is not stored, one log line names `x-8`, and `x-8` is in a single-bug batch

#### Scenario: Omitted bug
- **WHEN** `x-9` is in `omitted_bugs`
- **THEN** no batch holds `x-9`

#### Scenario: Repo without single intake
- **WHEN** repo `lib` has no single intake and the bug step leaves `lib-3` ungrouped
- **THEN** no single-bug batch is made for `lib-3`

### Requirement: Bug batches of a single-intake repo are placed and proposed
REQ-766: When storing a ranking, orch SHALL put each bug batch of a single-intake repo after the expedited and pinned batches, right before the first other change batch whose best open-candidate priority is worse than the bug batch's best bug priority, bug batches by priority then input order. No epic or `bugs` record SHALL be made for them; `propose` SHALL take them like change batches.

#### Scenario: P1 bug batch before a P2 change batch
- **WHEN** the final step ranks change batches `a` (P2) then `b` (P1), and the bug step returns bug batch `gate-bugs` whose best bug is P1
- **THEN** the stored order is `a`, `bugs:gate-bugs`, `b`

#### Scenario: Pinned batch stays first
- **WHEN** batch `b` (P3) is pinned and bug batch `gate-bugs` is P1
- **THEN** the stored order starts with `b`, then `bugs:gate-bugs`

#### Scenario: Nothing applied
- **WHEN** `autonomy = 3`, repo `app` has single intake and a ranking stores bug batch `gate-bugs`
- **THEN** no epic `Bug batch gate-bugs` is created, no `bugs` record exists, and the members keep their parents

#### Scenario: Proposed like a change batch
- **WHEN** `propose` of repo `app` takes `bugs:gate-bugs` with `x-7` and `x-9`
- **THEN** a change ticket and a proposal ticket are created, and the proposer's batch JSON has `candidates` `[]` and both bug rows

## MODIFIED Requirements

### Requirement: The ranking input lists open bugs and untriaged backlog tickets
The ranking input SHALL hold `bugs`: one row per open, non-epic, unheld non-candidate ticket with no parent and no plan record that is of type `bug` with a `role:` label (in a single-intake repo with or without one), or carries `backlog` without one. A row SHALL hold id, db, title, priority, type, role, labels, origin, `text_chars`, a `summary` of at most 300 characters and the `Files:` and `Affects:` entries, never notes, and SHALL cost no `bd` call beyond `bd list --all` (REQ-499).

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

#### Scenario: Bug without a role in a single-intake repo
- **WHEN** repo `app` has single intake and `x-10` is open, of type `bug`, has no label and no parent
- **THEN** the input's `bugs` has a row for `x-10` with role null

#### Scenario: Bug without a role elsewhere
- **WHEN** repo `lib` has no single intake and `lib-4` is open, of type `bug`, with no label and no parent
- **THEN** no row for `lib-4` is in `bugs`

### Requirement: The ranking result can batch and triage bugs
The bug step result MAY hold `fold`, `bug_batches` (name, bugs of one db, reason), `triage` (id, verdict `design-sized`, reason) and `overlaps` (id, with, reason). orch SHALL accept only bug ids of the input, each at most once across folds and batches, bug batch names unique with `batches`, and drop the rest with a log line. In a single-intake repo a batch SHALL hold 1 to 10 bugs, with or without a role; elsewhere 2 to 10 with a role (REQ-501).

#### Scenario: Bug batch stored
- **WHEN** a result has the bug batch `gate-bugs` with `x-7` and `x-9`, both bug rows with a role
- **THEN** orch stores it and `orch candidates` shows it under the key `bugs:gate-bugs`

#### Scenario: Roleless bug in a batch
- **WHEN** repo `lib` has no single intake and a bug batch names `lib-8`, a backlog row without a role, and two bugs with a role
- **THEN** `lib-8` is dropped from the batch, the drop is logged, and the batch keeps the other two

#### Scenario: Roleless bug in a single-intake batch
- **WHEN** repo `app` has single intake and a bug batch names `x-8`, a backlog row without a role, and one bug with a role
- **THEN** orch stores the batch with both

#### Scenario: Batch across repos
- **WHEN** a bug batch names one bug of database `a` and one of database `b`
- **THEN** the bug batch is dropped and the drop is logged

#### Scenario: Bug named twice
- **WHEN** `x-7` is in the bug batch `gate-bugs` and folded into the candidate `x-3` of the change batch `doctor`
- **THEN** only its first place in result order keeps it, and the second is logged as dropped

#### Scenario: Unknown verdict
- **WHEN** a `triage` entry has verdict `urgent`
- **THEN** the entry is dropped and the drop is logged

#### Scenario: Bug batch name taken by a change batch
- **WHEN** the bug step returns the bug batch `doctor` and the final step returns the change batch `doctor`
- **THEN** the bug batch is dropped and the drop is logged

### Requirement: The bug step folds bugs into candidates
The bug step input SHALL hold the bug rows and an index of the open candidates (id, db, title cut at 80, priority, detail file). Its result MAY hold `fold` (bug, candidate, reason). orch SHALL accept a fold only for a bug row with a role (in a single-intake repo any bug row), an indexed candidate of the same db, each bug once across folds and bug batches, at most 10 per candidate, and SHALL put a candidate's folded bugs into the `bugs` of its batch. (REQ-545)

#### Scenario: Bug folded into a candidate
- **WHEN** the bug step folds `x-7` into the candidate `x-3` and the final step puts `x-3` into batch `doctor`
- **THEN** the stored batch `doctor` has `bugs` `["x-7"]`, and the final step input showed `x-7` only as a folded id of `x-3`

#### Scenario: Fold across repos
- **WHEN** a fold names a bug of database `a` and a candidate of database `b`
- **THEN** the fold is dropped and the drop is logged

#### Scenario: Bug folded and batched
- **WHEN** `x-7` is in a fold and in the bug batch `gate-bugs`
- **THEN** only its first place in result order keeps it, and the second is logged as dropped

#### Scenario: Folded candidate in no batch
- **WHEN** `x-7` is folded into `x-3` and no batch of the final step holds `x-3`
- **THEN** `x-7` is in no stored batch and a log line names both

#### Scenario: Roleless bug folded in a single-intake repo
- **WHEN** repo `app` has single intake and the bug step folds the roleless backlog row `x-8` into the candidate `x-3`
- **THEN** the fold is stored

### Requirement: Bug batches and verdicts are shown and applied by autonomy and origin
`orch candidates` SHALL show bug batches (key `bugs:<name>`), triage verdicts (key `tr:<n>`) and overlaps (no key), and `--json` the lists `bug_batches`, `triage` and `overlaps`. At autonomy 0 orch SHALL apply none, at 1 only by `orch candidates accept`, at 2 and 3 by itself when every ticket they name has origin `agent`; any other SHALL wait for `accept`. A bug batch of a single-intake repo SHALL never be applied; it is proposed (REQ-502).

#### Scenario: Level 0
- **WHEN** `autonomy = 0` and a ranking returns a bug batch and a verdict
- **THEN** no ticket in Beads changes

#### Scenario: Agent-filed tickets at level 2
- **WHEN** `autonomy = 2` and a ranking returns the verdict `tr:0` for the agent-filed `x-8`
- **THEN** orch applies it after storing the ranking, without `accept`

#### Scenario: Human-filed ticket at level 3
- **WHEN** `autonomy = 3`, repo `lib` has a pipeline without a `propose` step, and a ranking returns a bug batch holding the human-filed `lib-9`
- **THEN** the batch is not applied until `orch candidates accept bugs:<name>`

#### Scenario: Overlap shown only
- **WHEN** a ranking returns an overlap of `x-7` with the candidate `x-3`
- **THEN** `orch candidates` shows it, it has no accept key, and no ticket changes

#### Scenario: Single-intake bug batch not applied
- **WHEN** repo `app` has single intake and the user runs `orch candidates accept bugs:gate-bugs`
- **THEN** no epic is created, the command says the batch is proposed by the pipeline, and no ticket changes
