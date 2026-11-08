# read-model Specification

## Purpose
TBD - created by archiving change read-model. Update Purpose after archive.

## Requirements

### Requirement: One read model per command
REQ-614: `orch status`, `orch pending` and `orch queue` SHALL each build one immutable read model per run and render from it. Building it SHALL read each repo's open rows, ready rows and closed rows at most once, and each branch tip at most once. It SHALL write no state and take no lock that `orch run` needs. It SHALL gather blockers, questions and tool choices only for the views that print them.

#### Scenario: Marker computed once
- **WHEN** `orch status` runs with a ready-to-merge change epic that is listed both under `Ready to merge:` and under `Changes:`
- **THEN** the epic's branch tip is read once and both lines show the same marker

#### Scenario: Read-only
- **WHEN** `orch run` holds its lock and `orch status`, `orch pending` and `orch queue --all` run
- **THEN** each exits 0 and `state.json` is byte-identical afterwards

#### Scenario: No extra reads for status
- **WHEN** `orch status` runs on open tickets without a dependencies field
- **THEN** it reads no row with `bd show` to find blockers and chooses no tool

### Requirement: Unit state and change membership
REQ-615: The read model SHALL give each open ticket its labels, status, dispatch stage and position, and its change, which is the change unit whose epic it descends from. It SHALL give each change-level unit its state from its record, or `unplanned` for a slot unit without a record, plus its slot standing, open member tickets, branch, and the approval of its epic.

#### Scenario: Member of a change
- **WHEN** change `x` has epic `e`, and ticket `e.3` is open below `e`
- **THEN** the view of `e.3` names change `x`, and the view of `x` counts `e.3` among its open members

#### Scenario: Unplanned unit
- **WHEN** the pipeline of `app` holds change `y` in flight and no plan record of `y` exists
- **THEN** the read model has a change view of `y` with state `unplanned` and slot `holding`

#### Scenario: State from the record
- **WHEN** the record of change `x` has `"change_merge": "pending"` and a conflict in `a.py`
- **THEN** the change view of `x` has the state `conflict`

### Requirement: One waiting rule
REQ-616: The read model SHALL give each open ticket with a role of its repo's level that is not in the dispatch order one waiting reason. The reason SHALL be the first that applies, in this order: dispatch filter skip (the admission refusal of drain, provider pause or change slot before the ticket's own blocks), running ancestor, WIP limit, in progress, waiting for an answer, blocked by open tickets, not ready in Beads. The codes and details SHALL be those `orch queue --all` and `--json` print.

#### Scenario: Skip reason first
- **WHEN** `app-9` belongs to a change held by a base conflict and is also blocked by `app-6`
- **THEN** its waiting reason is `change-held`

#### Scenario: WIP detail
- **WHEN** `wip_limit` is 2, one ticket carries `awaiting-review`, one new ticket runs, and `app-4` is a ready new ticket
- **THEN** the waiting reason of `app-4` is `wip` with the detail `1 in review, 0 queued for merge, 1 new running, wip_limit 2`

#### Scenario: Drain detail
- **WHEN** a drain is set and `app-4` is a ready new ticket in no started change
- **THEN** the waiting reason of `app-4` is `drain`

### Requirement: One approval decision
REQ-617: The read model SHALL decide for each ready-to-merge row, with one pure function over gathered facts, whether a human must approve it now. The kinds are `hold`, `change-branch`, `approved`, `required`, `off`, `undecided`, `policy-human` and `policy-auto`, checked in that order. The decision SHALL agree with the merge decision for the same facts. Views SHALL print today's marker text for each kind.

#### Scenario: Change member
- **WHEN** a ready-to-merge ticket without the `needs-human` label merges into its change branch
- **THEN** its kind is `change-branch`, it needs no human, and `orch pending` prints `no approval needed: merges into its change branch <branch>`

#### Scenario: Hold wins
- **WHEN** a change member carries `ready-to-merge` and `needs-human`
- **THEN** its kind is `hold` and the marker is `needs your approval → orch approve <id>`

#### Scenario: Same answer as the merge
- **WHEN** the same facts are given to the read model's decision and to the merge decision, in every approval mode
- **THEN** both say the same about whether a human must approve

### Requirement: Views render only from the read model
REQ-618: The unit sections of `orch status`, and `orch pending` and `orch queue`, SHALL take every unit fact from the read model. Their functions in `cli.py` SHALL NOT call the Beads readers, the dispatch filter or order step, the stage or WIP count, the approval readers, the slot readers, or the blocker or tool lookups. Their output SHALL stay the same, except for the `Changes:` lines of REQ-619.

#### Scenario: Boundary check on the tree
- **WHEN** the boundary test parses `cli.py`
- **THEN** no view function calls one of the listed computing functions

#### Scenario: Old computation found
- **WHEN** a view function in a test snippet calls `flow.stage`
- **THEN** the boundary test fails and names the function and the call

#### Scenario: Same output
- **WHEN** `orch status`, `orch pending` and `orch queue --all --json` run on the fixtures of the existing view tests
- **THEN** each prints what it printed before this change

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
