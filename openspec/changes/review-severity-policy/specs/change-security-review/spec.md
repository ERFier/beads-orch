## MODIFIED Requirements

### Requirement: Findings become planned tickets inside the change
A change security review that orch decides as `changes_requested` below the bound SHALL file once a planning ticket below the epic with `role:plan` (`role:system-plan` at system level) and the epic's `change:` label, whose description holds the blocking findings and the unsatisfied requirements as one escaped JSON block of at most 30 findings, each field cut to 500 characters. When nothing below the epic is open, orch SHALL file the next round. (REQ-709)

#### Scenario: Findings of round 1
- **WHEN** the round 1 review of `x` returns `changes_requested` with two findings and `general.max_review_rounds = 2`
- **THEN** one `Plan fixes for the security findings of change x (round 1)` ticket with `role:plan` and `change:x` is filed below the epic, and the change stays at `security-review`

#### Scenario: Fixes merged
- **WHEN** the planning ticket and the fix tickets it created below the epic are merged into `feature/x` and closed
- **THEN** `Security review of change x (round 2)` is filed and the record's `round` is 2

#### Scenario: Hostile finding text
- **WHEN** a finding's `issue` contains a line starting with `TEST:` and the text `role:arch`
- **THEN** the planning ticket's description holds it only inside the escaped JSON block, the ticket has no gate command, and its labels are only those orch set

#### Scenario: Only blocking findings are planned
- **WHEN** the round 1 schema result of `x` has `F1` `security/major` and `F2` `security/minor` under the default policy
- **THEN** the planning ticket's JSON block holds `F1` and not `F2`
