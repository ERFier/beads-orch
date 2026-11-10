# flow-engine Specification

## Purpose
TBD - created by archiving change flow-engine-shadow. Update Purpose after archive.

## Requirements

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

### Requirement: Ticket and review records carry their flow node
Each ticket and review record SHALL store its state-machine node, and its unit view SHALL report that node as its state. A record stored without a node SHALL get one derived once from its labels, status and pending review, saved with its next write. Every transition SHALL publish one `UnitTransitioned` with the node left and the node reached, and the subscribers SHALL send no notification, journal line or follow-up for ticket or review units. (REQ-662)

#### Scenario: Node in the unit view
- **WHEN** a ticket's record stands at `attempt-gate` and its unit view is read
- **THEN** the view's state is `attempt-gate`, not `recorded`

#### Scenario: Record from an older orch
- **WHEN** `state.json` holds a ticket entry without `node` for a ticket labelled `awaiting-review`
- **THEN** the record is read at node `review`, and the next save stores `node` `review`

#### Scenario: Transition event
- **WHEN** a ticket moves from `attempt-gate` to `review`
- **THEN** the outbox gets one `UnitTransitioned` for `ticket:<db>:<id>` with `before` `attempt-gate`, `after` `review` and the saved record version, and no notification is sent for it

### Requirement: The engine makes every ticket and review transition
Ticket work, review processing, approval and merge SHALL report a fixed outcome and let the flow engine pick the edge from the stored node. The engine SHALL set the counters and the record's node. The edge's effects (labels, status, review ticket, hold, merge queue) SHALL run before the save. No other code SHALL compare a counter with its bound or set `awaiting-review`, `ready-to-merge` or `needs-human` on a ticket outside an effect or a hold. (REQ-663)

#### Scenario: Red gate below the bound
- **WHEN** a ticket at `attempt-gate` with `attempts` 0 and `max_attempts` 2 reports `gate-red`
- **THEN** its record stands at `implement` with `attempts` 1, its status is `open`, and the next run of the implementer is its second attempt

#### Scenario: Failure before the gate
- **WHEN** an implementer run returns no result file
- **THEN** the ticket moves `implement → attempt-gate` with `agent-failed`, then out of `attempt-gate` with `gate-red`, and the attempt counts like a red gate

#### Scenario: Retry is no new dispatch
- **WHEN** a ticket at `implement` is picked again after a red gate
- **THEN** no `selected` or `dispatched` transition is made, and the next transition is the outcome of the new run

#### Scenario: Escalation to another role
- **WHEN** a ticket's attempts are used up and its role's `escalate_to` names a role of kind `work`
- **THEN** it moves `attempt-gate → implement` by `escalated`, takes the new role, and its `attempts` and `review_rounds` are 0

#### Scenario: Cyclic escalation chain
- **WHEN** roles `a` and `b` escalate to each other and a ticket keeps failing
- **THEN** after as many escalations as there are configured roles it moves to `needs-human`

#### Scenario: No change over the base
- **WHEN** a ticket's green branch has the tree of its base
- **THEN** it moves `attempt-gate → closed` by `no-change`, is closed without review and publishes `UnitClosed` with outcome `unchanged`

#### Scenario: Effect fails
- **WHEN** creating the review ticket raises after a green gate
- **THEN** the record stays at `attempt-gate`, no `UnitTransitioned` is published, and the ticket is held as `dispatcher error` as today

#### Scenario: Every edge has an effect
- **WHEN** the unit test compares the effect table with the ticket and review levels
- **THEN** both have the same edge ids and every registered function resolves

#### Scenario: Bound parity
- **WHEN** `max_attempts`, `max_review_rounds` and `max_sendbacks` are each set to 1, 2 and 4 and a ticket keeps failing at that bound
- **THEN** it takes as many attempts, review rounds and send-backs before its hold as orch 0.57.0 did

### Requirement: Review units run the review level
A review unit `review:<db>:<rid>` SHALL move through the level `review` (start, run, needs-human, approved, changes-requested, closed), with its own attempts bounded by `max_attempts`. When it reaches `approved`, `changes-requested`, or `closed` by a base conflict, the reviewed ticket SHALL get the outcome `approved`, `changes-requested` or `base-conflict` from its node `review`. (REQ-664)

#### Scenario: Approved review
- **WHEN** the reviewer of ticket `t` returns `approved`
- **THEN** the review unit moves `run → approved`, and `t` moves `review → approval`

#### Scenario: Reviewer keeps failing
- **WHEN** the reviewer run fails twice with `max_attempts` 2
- **THEN** the review unit moves `run → run`, then `run → needs-human`, and the reviewed ticket stays at `review`

#### Scenario: Conflict before the review
- **WHEN** the reviewed branch conflicts with its base before the reviewer runs
- **THEN** the review unit moves `start → closed` by `base-conflict`, and the ticket moves `review → implement` by `base-conflict` while send-backs are left

#### Scenario: Rounds used up with a replan role
- **WHEN** a review requests changes with `review_rounds` 2 of 2 and `escalate_to` names a replan role with replans left
- **THEN** the ticket moves `review → replan` by `changes-requested`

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

### Requirement: Status views place units at their stored node
`orch graph` and the read model SHALL give a ticket or review unit that has a record the step `<level>:<node>` of its stored node (`ticket:` or `review:`), ahead of the label rules of REQ-432. Rows without a record SHALL keep those rules. (REQ-666)

#### Scenario: Ticket at human approval
- **WHEN** a ticket's record stands at `human-approval` and it carries `ready-to-merge`
- **THEN** its instance in `orch graph --format json` has the step `ticket:human-approval`

#### Scenario: Review unit
- **WHEN** a review unit's record stands at `run`
- **THEN** its instance has the step `review:run`

#### Scenario: Row without a record
- **WHEN** an open ticket with a `work` role was never dispatched and has no record
- **THEN** its step is `ticket:start` by the label rules

### Requirement: Base conflicts take the conflict bound in the ticket level
`flowdef` SHALL define the bound `conflict-sendbacks` (key `general.max_conflict_sendbacks`, default 3) on the `base conflict` edges out of `post-run-checks`, `review` and `merge`, with a `conflicts used up` edge to `needs-human` from each. The merge path SHALL report `base-conflict` for a base-sync conflict and `merge-failed` otherwise. The engine SHALL check `conflict_sendbacks` against its bound, then count it. (REQ-682)

#### Scenario: Base-sync conflict at merge
- **WHEN** the engine is asked for node `merge`, outcome `base-conflict`, `conflict_sendbacks` 0, `sendbacks` 3 and the default bounds
- **THEN** it picks the edge `merge>implement:base conflict`, gives `conflict_sendbacks` 1 and leaves `sendbacks` 3

#### Scenario: Red merge gate
- **WHEN** the engine is asked for node `merge`, outcome `merge-failed`, `sendbacks` 0 and `conflict_sendbacks` 3
- **THEN** it picks the edge `merge>implement:send-back` and gives `sendbacks` 1

#### Scenario: Conflicts used up
- **WHEN** the engine is asked for node `post-run-checks`, outcome `base-conflict` and `conflict_sendbacks` 3 with the default bound
- **THEN** it picks the edge `post-run-checks>needs-human:conflicts used up` and counts nothing

#### Scenario: The definition shows the bound
- **WHEN** the user runs `orch flow show --level ticket --format json`
- **THEN** the bounds include `conflict-sendbacks` with the key `general.max_conflict_sendbacks`, and `flowdef.validate` accepts the document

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
`specs.sync_specs`, `plan_change`, the mini change finish and the merge epilogue SHALL report a fixed outcome and let the engine pick the change-level edge from the stored node. Its effect (finish, security review filing, archive filing, change merge start, branch removal) SHALL run before the save. No other code SHALL finish, file the security review or archive of, start the change merge of, or reopen a change-level record. Stays and holds SHALL keep the node. (REQ-688)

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

#### Scenario: Security review filed by its edge
- **WHEN** every ticket of change `x` with an integration branch is closed and `general.security_review_role` is not empty
- **THEN** `sync_specs` reports `tickets-done` with the flag `security-review` (read from the change record, not from any Beads label), the change moves `tickets → security-review`, and the effect of that edge files the review ticket before the save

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
