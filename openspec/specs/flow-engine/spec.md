# flow-engine Specification

## Purpose
TBD - created by archiving change flow-engine-shadow. Update Purpose after archive.

## Requirements

### Requirement: The flow engine computes ticket-level transitions from the definition
`services/flowengine.FlowEngine` SHALL compute, without I/O, the edge the ticket level of `flowdef` takes from a node, an outcome, the unit's counters, the configured bounds and the flags `review-role`, `human-needed`, `integration` and `env-failure`. Its rule table SHALL hold exactly one rule per ticket-level edge id. When no rule or more than one rule fits, it SHALL say so instead of guessing. (REQ-648)

#### Scenario: Retry within the attempts bound
- **WHEN** the engine is asked for node `attempt-gate`, outcome `gate-red`, `attempts` 1, `max_attempts` 2 and no `env-failure`
- **THEN** it expects the edge `attempt-gate>implement:red`

#### Scenario: Attempts used up
- **WHEN** the engine is asked for node `attempt-gate`, outcome `gate-red`, `attempts` 2, `max_attempts` 2, `replans` 0 and `max_replans` 1
- **THEN** it expects the edge `attempt-gate>replan:attempts used up`

#### Scenario: Configured bound
- **WHEN** `orch.toml` sets `[general] max_review_rounds = 4` and the engine is asked for node `review`, outcome `changes-requested` and `review_rounds` 3
- **THEN** it expects the edge `review>implement:changes_requested`

#### Scenario: Rules match the definition
- **WHEN** an edge is added to `flowdef.TICKET` without a rule
- **THEN** the unit test comparing the rule table with the definition fails and names the edge id

#### Scenario: No rule fits
- **WHEN** the engine is asked for node `approval` and outcome `gate-red`
- **THEN** it returns no edge and the reason `no-rule`

### Requirement: Every ticket and review transition is shadowed
Where the code moves a ticket or review unit between ticket-level nodes, it SHALL call `app.flowshadow.observe` after it acted, with the unit, the node left, the outcome and the node chosen. The table `OBSERVED` SHALL name an observation site for every ticket-level edge, or mark it as made by a human outside orch. The shadow SHALL decide nothing: its errors SHALL be caught and logged once per type, and the flow SHALL be unchanged. (REQ-649)

#### Scenario: Every edge has a site
- **WHEN** the unit test compares `OBSERVED` with `flowdef.TICKET`
- **THEN** both have the same edge ids, every site resolves to a function, and only `needs-human>closed:closed` is marked as made by a human

#### Scenario: Shadow error changes nothing
- **WHEN** the engine raises on every call and a ticket runs through a red gate, a green gate, a review and a merge
- **THEN** the ticket takes the same steps, labels and merge as with a working engine, and the log has one `flow shadow: RuntimeError` line

#### Scenario: Clean flow
- **WHEN** a ticket runs with the fake agent through a red gate, a retry, a review with changes requested, a second review that approves, and a merge into the base
- **THEN** the journal has no `flow-drift` line

### Requirement: Review units are shadowed at the review node
A review unit SHALL be observed at its creation as `start → review` with the outcome `review-requested`, and at its verdict with the edge its verdict takes out of `review`, using the reviewed ticket's counters. A review unit created while the shadow last saw its reviewed ticket at another node than `review` SHALL give an `out-of-step` drift for the review unit. (REQ-650)

#### Scenario: Review request
- **WHEN** a ticket's attempt gate passes and the code creates review ticket `r`
- **THEN** the shadow observes the ticket's edge `attempt-gate>review:green` and the review unit `review:<db>:r` at `start → review`, and reports no drift

#### Scenario: Review for a ticket elsewhere
- **WHEN** a review unit is created for a ticket the shadow last saw at `merge`
- **THEN** one `out-of-step` drift names the review unit, `from` `start` and the reviewed ticket's node `merge`

### Requirement: Shadow differences are logged and journaled
The shadow SHALL remember the code's node and report `no-edge`, `out-of-step`, `no-rule` and `other-target`. It SHALL read `gate-red` from `attempt-gate` after `implement` or `post-run-checks` as a pre-gate failure, `start` after `implement`, `attempt-gate` or `replan` as a new dispatch, and `merge` after `human-approval` as approved elsewhere. Each drift SHALL be one `flow-drift` journal line, logged once per signature and process, at most 20, then once naming `orch flow drift`. (REQ-651)

#### Scenario: Other target
- **WHEN** the code moves a ticket from `attempt-gate` with outcome `gate-red`, `attempts` 1 of 2, to `needs-human`
- **THEN** one `flow-drift` line has `kind` `other-target`, `to` `needs-human` and `expected` `implement`, and the log has one `flow drift: other-target` line

#### Scenario: Repeated signature
- **WHEN** the same drift signature occurs for three tickets in one process
- **THEN** the journal has three `flow-drift` lines and the log has one

#### Scenario: Many signatures
- **WHEN** 25 different drift signatures occur in one process
- **THEN** the log has 20 drift lines and one line `flow drift: more signatures, see orch flow drift`

#### Scenario: Journal off
- **WHEN** `[general] journal = false` and a drift occurs
- **THEN** no `runs.jsonl` is written and the log line is still written

#### Scenario: One drift does not repeat
- **WHEN** a ticket takes an `other-target` drift into `needs-human` and is later dispatched again after the label is removed
- **THEN** the later observation `start → dispatch` is taken as `needs-human>dispatch:label removed` and reports no drift

#### Scenario: Failure before the gate
- **WHEN** the shadow last saw a ticket at `implement` or `post-run-checks`, and the code observes `attempt-gate → implement` with outcome `gate-red`, `attempts` 1 of 2
- **THEN** no `flow-drift` line is written, and the shadow remembers the ticket at `implement`

#### Scenario: Wrong decision after a failure before the gate
- **WHEN** the shadow last saw a ticket at `implement`, and the code observes `attempt-gate → needs-human` with outcome `gate-red`, `attempts` 1 of 2 and no `env-failure`
- **THEN** one `flow-drift` line has `kind` `other-target`, `from` `attempt-gate` and `expected` `implement`, and none has `kind` `out-of-step`

#### Scenario: Retry after a red gate
- **WHEN** a ticket's red gate is observed as `attempt-gate → implement` and the loop picks it again, observing `start → dispatch` and `dispatch → implement`
- **THEN** no `flow-drift` line is written

#### Scenario: Retry after an escalation
- **WHEN** the shadow last saw a ticket at `attempt-gate` or `replan`, and the loop picks it again, observing `start → dispatch` and `dispatch → implement`
- **THEN** no `flow-drift` line is written

#### Scenario: Approval in another process
- **WHEN** the dispatcher's shadow last saw a ticket at `human-approval`, `orch approve` observes `human-approval → merge` in its own process, and the dispatcher then observes `merge → merged` into the base
- **THEN** no `flow-drift` line is written, and the dispatcher's shadow forgets the ticket

#### Scenario: Wrong step after an approval in another process
- **WHEN** the dispatcher's shadow last saw a ticket at `human-approval` and observes `merge → needs-human` with outcome `merge-failed` and `sendbacks` 0 of 3
- **THEN** one `flow-drift` line has `kind` `other-target`, `from` `merge` and `expected` `implement`, and none has `kind` `out-of-step`

#### Scenario: Merge out of step elsewhere
- **WHEN** the shadow last saw a ticket at `review` and observes `merge → merged`
- **THEN** one `flow-drift` line has `kind` `out-of-step` and `expected` `review`

#### Scenario: Journal line fields
- **WHEN** the shadow reports a drift and `[general] journal` is on
- **THEN** the `flow-drift` line has the fields `repo`, `unit`, `level`, `kind`, `from`, `outcome`, `to` and `expected`

### Requirement: orch flow drift reports the shadow differences
`orch flow drift [--repo DB] [--format text|json]` SHALL read the `flow-drift` journal lines, group them by signature and print per signature the count, kind, unit kind, `from --outcome--> to`, expected node, last unit and last time, most frequent first. It SHALL exit 0 with no drift or a journal that is off, 1 with drift and 2 for an unknown repo. It SHALL take no lock, read no state, start no process and escape every printed value. (REQ-652)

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
