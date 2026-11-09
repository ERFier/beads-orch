## ADDED Requirements

### Requirement: Change-level records carry their flow node
Each Change, BugBatch and MiniChange record SHALL store a node of the change level, and each Archive a node of the archive level; the unit view SHALL report it as the state. A record without a node SHALL get one derived once from its fields (an Archive from its ticket), saved with its next write. Every transition SHALL publish one `UnitTransitioned`, and the subscribers SHALL act on none of these units. (REQ-687)

#### Scenario: Node in the unit view
- **WHEN** a change record stands at `archive` and its unit view is read
- **THEN** the view's state is `archive`, not a state derived from its fields

#### Scenario: Record from an older orch
- **WHEN** `state.json` holds a change entry without `node` that has an archive ticket and no `change_merge`
- **THEN** the record is read at node `archive`, and the next save stores `node` `archive`

#### Scenario: Entry nodes
- **WHEN** `orch plan` records a new folder, a bug batch is applied and a replan opens a mini change
- **THEN** the Change is stored at `plan`, and the BugBatch and the MiniChange at `tickets`, without a transition event

#### Scenario: Transition event
- **WHEN** a change moves from `tickets` to `archive`
- **THEN** the outbox gets one `UnitTransitioned` for `change:<db>:<key>` with `before` `tickets`, `after` `archive` and the saved version, and no notification, journal line or follow-up is made for it

### Requirement: The engine makes every change-level transition
`specs.sync_specs`, `plan_change`, the mini change finish and the merge epilogue SHALL report a fixed outcome and let the engine pick the change-level edge from the stored node. Its effect (finish, archive filing, change merge start, branch removal) SHALL run before the save. No other code SHALL finish, file the archive of, start the change merge of, or reopen a change-level record. Stays and holds SHALL keep the node. (REQ-688)

#### Scenario: Tickets done without archive or integration
- **WHEN** every ticket of a Spec Kit change without an integration branch is closed
- **THEN** it moves `tickets → done`, its epic is closed with `All tickets of the spec folder are merged`, and `UnitClosed` with outcome `finished` is published

#### Scenario: OpenSpec change files its archive
- **WHEN** every ticket of an OpenSpec change with an epic is closed and no late child is open
- **THEN** it moves `tickets → archive`, one archive ticket is filed with the change merge priority, and its Archive stands at `start`

#### Scenario: Archived change with an integration branch
- **WHEN** the archive ticket of a change with an integration branch is closed
- **THEN** the change moves `archive → change-merge` and its change merge starts once

#### Scenario: Change merge done
- **WHEN** the merge service merges the change's integration branch into the base
- **THEN** the change moves `change-merge → done` and its integration branch is deleted

#### Scenario: Late child
- **WHEN** every recorded ticket is closed but the epic has another open descendant
- **THEN** the change stays at `tickets`, `waiting_for` names the descendant, and no transition is made

#### Scenario: Mini change closed without a merge
- **WHEN** the epic of a mini change is closed and its branch is not in the base
- **THEN** the mini change moves `tickets → done` by `epic-closed`, its branch is kept, and the epic gets `replan-done`

#### Scenario: Effect fails
- **WHEN** closing the epic raises while a change moves `tickets → done`
- **THEN** the record stays at `tickets`, no `UnitTransitioned` is published, and the next pass reports `tickets-done` again

#### Scenario: Every edge has an effect
- **WHEN** the unit test compares the change-level effect table with the engine-run edges of the change and archive levels
- **THEN** both have the same keys and every registered function resolves

### Requirement: Archive units run the archive level
An archive unit `archive:<db>:<change key>` SHALL move through the level `archive` (start, run, merge, needs-human, archived, closed). `process_archive` SHALL report `dispatched`, `archived`, `archive-failed` or `cannot-run`. The edge `run → merge` SHALL rewrite the links into the change, commit and hand the ticket to the merge. The change SHALL get `archived` at its next pass once the archive ticket is closed. (REQ-689)

#### Scenario: Archived and merged
- **WHEN** the archive CLI, the checks and the validation pass and the archive ticket later merges
- **THEN** the Archive moves `start → run → merge → archived`, a how page's link to the delta spec points at the living spec, and the next pass moves the change out of `archive`

#### Scenario: Validation fails
- **WHEN** `openspec validate --all` fails after the archive CLI
- **THEN** the Archive moves `run → needs-human`, the worktree is reset, the ticket is `open` with `needs-human` and the text `archiving <name> failed:`, and no link is rewritten

#### Scenario: Link rewrite fails
- **WHEN** the link rewrite raises `OSError`
- **THEN** the Archive moves `run → needs-human` with the text `could not rewrite the links to <name>:`, and nothing is committed

#### Scenario: Sent back
- **WHEN** the archive ticket's merge sends it back and its branch is dropped
- **THEN** the Archive moves `merge → run` and archives again from the base tip

### Requirement: Status views place change-level units at their stored node
`orch graph` and the read model SHALL give a change ticket whose change has a record the step `change:<node>`, and an archive ticket whose change has an Archive the step `archive:<node>`, ahead of the rules of REQ-432. Rows without a record SHALL keep those rules. (REQ-690)

#### Scenario: Change merge
- **WHEN** a change record stands at `change-merge`
- **THEN** its change ticket's instance in `orch graph --format json` has the step `change:change-merge`

#### Scenario: Archive running
- **WHEN** an Archive stands at `run`
- **THEN** its archive ticket's instance has the step `archive:run`

#### Scenario: Proposal without a record
- **WHEN** the system repo's pipeline run has the change ticket `sys-1` at its `propose` step and no change record names it
- **THEN** the instance `sys:sys-1` has the step `change:propose`

## MODIFIED Requirements

### Requirement: The flow engine computes ticket-level transitions from the definition
`services/flowengine.FlowEngine` SHALL decide, without I/O, the edge that the ticket, review, change or archive level of `flowdef` takes from a node and an outcome, given the counters, the bounds and fixed flags, and the counters after it (today's arithmetic per bound). Its rules SHALL match exactly the edges reachable from the level's entry nodes. When no rule or several fit, it SHALL refuse. (REQ-648)

#### Scenario: Retry within the attempts bound
- **WHEN** the engine is asked for node `attempt-gate`, outcome `gate-red`, `attempts` 0, `max_attempts` 2 and no `env-failure`
- **THEN** it picks the edge `attempt-gate>implement:red` and gives `attempts` 1

#### Scenario: Attempts used up
- **WHEN** the engine is asked for node `attempt-gate`, outcome `gate-red`, `attempts` 1, `max_attempts` 2, `replans` 0, `max_replans` 1 and the flag `escalate-replan`
- **THEN** it picks the edge `attempt-gate>replan:attempts used up`

#### Scenario: Configured bound
- **WHEN** `orch.toml` sets `[general] max_review_rounds = 4` and the engine is asked for node `review`, outcome `changes-requested` and `review_rounds` 3
- **THEN** it picks the edge `review>implement:changes_requested` and gives `review_rounds` 4

#### Scenario: Rules match the definition
- **WHEN** an edge is added to `flowdef.TICKET`, the review, the change or the archive level without a rule
- **THEN** building the engine fails, and the unit test comparing the rule table with the definition fails and names the edge id

#### Scenario: No rule fits
- **WHEN** the engine is asked for node `approval` and outcome `gate-red`
- **THEN** it returns no edge and the reason `no-rule`

#### Scenario: Change tickets done
- **WHEN** the engine is asked for change node `tickets`, outcome `tickets-done` and the flags `openspec` and `integration`
- **THEN** it picks the edge `tickets>archive:done`

#### Scenario: Proposal edges have no rule
- **WHEN** the change level's rule table is built
- **THEN** it has no rule for an edge out of `start`, `propose`, `approve-proposal` or `proposal-merge`

### Requirement: orch flow drift reports refused transitions
`orch flow drift [--repo DB] [--format text|json]` SHALL read the `flow-drift` journal lines (refusals and older shadow lines), group them by signature and print per signature the count, kind, unit kind (from the unit prefix), `from --outcome--> to`, expected node, last unit and last time, most frequent first. It SHALL exit 0 with no drift or the journal off, 1 with drift, 2 for an unknown repo. It SHALL take no lock, read no state, start no process and escape every value. (REQ-652)

#### Scenario: No drift
- **WHEN** the journal has no `flow-drift` line and the user runs `orch flow drift`
- **THEN** it prints `flow drift: no drift recorded` and exits 0

#### Scenario: Grouped report
- **WHEN** the journal has three `flow-drift` lines with one signature and one with another
- **THEN** `orch flow drift` prints two lines, the one with count 3 first, and exits 1

#### Scenario: JSON
- **WHEN** the user runs `orch flow drift --format json`
- **THEN** stdout is one JSON object with `schema` `orch-flow-drift`, `v` 1 and a list `drifts`

#### Scenario: Other repo filtered
- **WHEN** the journal has drift lines of repos `a` and `b` and the user runs `orch flow drift --repo a`
- **THEN** only the signatures of repo `a` are printed

#### Scenario: Unknown repo
- **WHEN** the user runs `orch flow drift --repo nope`
- **THEN** it prints `flow drift: unknown repo 'nope'` to stderr and exits 2

#### Scenario: Change-level unit kind
- **WHEN** the journal has a `no-rule` line for the unit `change:a:openspec/changes/x`
- **THEN** its signature has the unit kind `change`

### Requirement: A refused transition holds the unit
When no edge or several fit a unit's node and outcome, the engine SHALL make no transition. The unit SHALL keep its node and be held for a human with the reason `flow: no edge for <outcome> at <node>`: a ticket or review itself, a change-level unit through its epic, an Archive through its ticket. One `no-rule` `flow-drift` line SHALL be written, and the log one line per signature per process, at most 20 signatures over all levels. (REQ-665)

#### Scenario: Outcome from the wrong node
- **WHEN** a ticket stored at `review` reports `gate-red`
- **THEN** its node stays `review`, it gets the label `needs-human` with the reason `flow: no edge for gate-red at review`, and the journal has one `flow-drift` line with `kind` `no-rule`

#### Scenario: Release after a refusal
- **WHEN** the human removes the `needs-human` label of a refused ticket stored at `implement`
- **THEN** the next pick runs the implementer again from `implement` without a `selected` transition

#### Scenario: Journal off
- **WHEN** `[general] journal = false` and a transition is refused
- **THEN** no `runs.jsonl` is written, and the hold and the log line still happen

#### Scenario: Change refused
- **WHEN** a change stored at `plan` gets the outcome `archived`
- **THEN** its node stays `plan`, its epic gets `needs-human` with the reason `flow: no edge for archived at plan`, and the journal has one `no-rule` line for `change:<db>:<key>`
