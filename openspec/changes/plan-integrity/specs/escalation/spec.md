## ADDED Requirements

### Requirement: A ticket with open sub-tickets waits for them
orch SHALL NOT dispatch a ticket that is not an epic while any of its descendants is open. When the last descendant is closed, the ticket SHALL become dispatchable again without a human step. The replanner prompt SHALL NOT ask the agent for a dependency from the original to its sub-tickets.

#### Scenario: Replan with sub-tickets
- **WHEN** a replan of `x.2` creates `x.2.1` and `x.2.2` and finishes
- **THEN** `x.2` is not dispatched while either is open
- **AND** once both are closed, `x.2` is dispatched in its new role

#### Scenario: Replanner prompt
- **WHEN** the bundled `replanner.md` is rendered
- **THEN** it does not contain `bd dep add $TICKET`

### Requirement: A ticket with open sub-tickets is not merged
Before merging a ticket, orch SHALL check for open descendants. If any is open, orch SHALL NOT merge; the ticket SHALL keep `ready-to-merge`, get `needs-human`, and the log SHALL name the open descendants. No attempt is counted.

#### Scenario: Sub-ticket opened after the work was approved
- **WHEN** a ready-to-merge ticket gets a new open child before the merge
- **THEN** the branch is not merged, the ticket keeps `ready-to-merge` and gets `needs-human`
- **AND** the log names the open child
