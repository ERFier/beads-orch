## ADDED Requirements

### Requirement: The graph is built from one read model
REQ-658: `orch graph` SHALL build one read model per run with the graph need and render from it. With that need the builder SHALL read each repo's rows with one `bd list --all`, the dependencies of the selected rows with at most one `bd show` per repo, and the question files and the journal once. A repo whose read fails SHALL be left out and named in the model's problems. It SHALL write no state and take no lock.

#### Scenario: One list per repo
- **WHEN** `orch graph` runs in a workspace with the repos `a` and `b`
- **THEN** the fake `bd` sees one `list --all` and no `list` without `--all` in each repo

#### Scenario: Failing repo
- **WHEN** `bd list --all` fails in repo `b` and works in repo `a`
- **THEN** the read model holds the rows of `a`, and its problems hold one line naming `b`

#### Scenario: Graph need not gathered
- **WHEN** `orch status` builds its read model and code reads the graph view of it
- **THEN** a `LookupError` names the missing graph need

### Requirement: Flow instances are classified once
REQ-659: The read model SHALL give each selected row and each far end, with one pure projection over gathered facts, its instance kind, step, status, role, loop counts, path, queue position and relations, by the rules of the orch-graph spec. A change instance's step SHALL take the pipeline run and the change record from the facts and the open descendants from all rows of its repo.

#### Scenario: Same document
- **WHEN** `orch graph --format json` runs on the fixtures of the existing graph tests
- **THEN** it prints what it printed before this change, except the steps of ready-to-merge rows and the queue of tickets below a running ticket

#### Scenario: Change merge from the record
- **WHEN** change ticket `app-4` is open, its change record has `integration` true and names `app-4` as its change ticket, and no descendant of `app-4` is open
- **THEN** the instance `app:app-4` has the step `change:change-merge`

#### Scenario: Far-end change
- **WHEN** `orch graph app-9` runs, `app-9` is blocked by change ticket `app-4`, and `app-4.1` is open with a role of kind `plan`
- **THEN** `app:app-4` is a far end with the step `change:plan`

### Requirement: The ready-to-merge step follows the approval decision
REQ-660: For a `ready-to-merge` row without `needs-human`, the read model SHALL give the step from the row's approval decision (REQ-617): `ticket:human-approval` when a human must approve, `ticket:merge` when none must, and `ticket:approval` when the decision is `undecided` or the row has none. `orch status`, `orch pending` and `orch graph` SHALL show the same decision for a row.

#### Scenario: Change member
- **WHEN** a ready-to-merge ticket without `needs-human` merges into its change branch
- **THEN** its instance has the step `ticket:merge`, and `orch pending` prints `no approval needed: merges into its change branch <branch>` for it

#### Scenario: Approval required
- **WHEN** the repo sets `require_approval = true` and `app-3` is ready to merge into the base branch without a stored approval
- **THEN** its instance has the step `ticket:human-approval`

#### Scenario: Undecided
- **WHEN** the repo sets `require_approval = "policy"` and `app-3` is ready to merge with no stored decision
- **THEN** its instance has the step `ticket:approval`

#### Scenario: Hold wins
- **WHEN** a change member carries `ready-to-merge` and `needs-human`
- **THEN** its instance has the step `ticket:needs-human`

### Requirement: The graph renders only from the read model
REQ-661: `graph.py` SHALL take every instance, relation and problem from the read model and only cut text, add the flow levels and assemble the document. It SHALL NOT import the Beads, state, store, journal, loop, `cli` or `gitops` modules, and SHALL NOT select or classify rows. `cli.pause_inputs` and `flow.waiting` SHALL be removed.

#### Scenario: Boundary check on the tree
- **WHEN** the boundary test parses `graph.py`
- **THEN** it finds no forbidden import and no definition or call of a removed name

#### Scenario: Old classification found
- **WHEN** a test snippet of `graph.py` imports `beads` and calls `beads.all_issues`
- **THEN** the boundary test fails and names the import and the call
