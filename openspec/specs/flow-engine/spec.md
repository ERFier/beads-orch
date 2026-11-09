# flow-engine Specification

## Purpose
TBD - created by archiving change flow-engine-shadow. Update Purpose after archive.

## Requirements

### Requirement: The flow engine computes ticket-level transitions from the definition
`services/flowengine.FlowEngine` SHALL decide, without I/O, the edge that the ticket or review level of `flowdef` takes from a node and an outcome, given the unit's counters, the configured bounds and fixed flags. It SHALL also give the counters after the edge, using today's arithmetic per bound. Its rule table SHALL hold exactly one rule per edge id of both levels. When no rule or more than one rule fits, it SHALL refuse instead of guessing. (REQ-648)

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
- **WHEN** an edge is added to `flowdef.TICKET` or to the review level without a rule
- **THEN** building the engine fails, and the unit test comparing the rule table with the definition fails and names the edge id

#### Scenario: No rule fits
- **WHEN** the engine is asked for node `approval` and outcome `gate-red`
- **THEN** it returns no edge and the reason `no-rule`

### Requirement: orch flow drift reports refused transitions
`orch flow drift [--repo DB] [--format text|json]` SHALL read the `flow-drift` journal lines (the engine's refusals and older shadow lines), group them by signature and print per signature the count, kind, unit kind, `from --outcome--> to`, expected node, last unit and last time, most frequent first. It SHALL exit 0 with no drift or a journal that is off, 1 with drift and 2 for an unknown repo. It SHALL take no lock, read no state, start no process and escape every printed value. (REQ-652)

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
When no edge or more than one edge fits a unit's node and outcome, the engine SHALL make no transition. The unit SHALL keep its node and be held for a human with the reason `flow: no edge for <outcome> at <node>`, and one `flow-drift` journal line with kind `no-rule` SHALL be written. The log SHALL get one line per signature per process, at most 20 signatures. (REQ-665)

#### Scenario: Outcome from the wrong node
- **WHEN** a ticket stored at `review` reports `gate-red`
- **THEN** its node stays `review`, it gets the label `needs-human` with the reason `flow: no edge for gate-red at review`, and the journal has one `flow-drift` line with `kind` `no-rule`

#### Scenario: Release after a refusal
- **WHEN** the human removes the `needs-human` label of a refused ticket stored at `implement`
- **THEN** the next pick runs the implementer again from `implement` without a `selected` transition

#### Scenario: Journal off
- **WHEN** `[general] journal = false` and a transition is refused
- **THEN** no `runs.jsonl` is written, and the hold and the log line still happen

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
