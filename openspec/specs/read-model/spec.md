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
