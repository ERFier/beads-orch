## MODIFIED Requirements

### Requirement: Proposing the next batch
The `propose` step SHALL take the next batch, create its change ticket, and run the `propose` role with the candidates as untrusted input in a proposal ticket below it, merging the folder through the normal ticket flow (validate command, review, merge gate). `approve-proposal` SHALL wait for `orch approve` on the proposal ticket unless removed from `steps`. `plan` SHALL plan the merged change below the change ticket and note the plan ticket on the batch's candidates.

#### Scenario: Proposal waits for approval
- **WHEN** the propose step has merged change `y` and `approve-proposal` is the next step
- **THEN** no plan ticket exists until the user runs `orch approve` on the proposal ticket

#### Scenario: Plan below the change ticket
- **WHEN** the user runs `orch approve` on the merged proposal of change `y` and the `plan` step runs
- **THEN** the plan ticket and the proposal ticket are both children of the change ticket `Change y`
