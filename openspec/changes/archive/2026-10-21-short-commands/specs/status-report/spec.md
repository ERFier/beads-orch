## ADDED Requirements

### Requirement: Approvals waiting for the loop are shown
`orch status` and `orch pending` SHALL show, next to each `ready-to-merge` ticket or epic with a recorded approval, who approved it and when, and that `orch run` merges it at its next pass.

#### Scenario: Approved ticket before the next pass
- **WHEN** the user has run `orch approve T` and `orch run` has not made a pass since
- **THEN** `orch status` and `orch pending` list T with the approving user, the time and that the loop merges it next
