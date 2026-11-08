## MODIFIED Requirements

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
