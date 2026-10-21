## ADDED Requirements

### Requirement: orch approve records the approval
`orch approve <id>…` SHALL, for each `ready-to-merge` ticket or change epic, record who approved, when, and the tip of the branch to be merged, remove `needs-human` from a held merge, print that `orch run` merges it at its next pass, and exit. It SHALL NOT run a gate or a merge. An id without `ready-to-merge` or with an unreadable tip SHALL be skipped with a message.

#### Scenario: Approve records and exits
- **WHEN** the user runs `orch approve T` for a ticket with `ready-to-merge` in a repo with `require_approval = true`
- **THEN** the state holds the approval of T with user, time and tip, T is not merged yet, and no gate ran

#### Scenario: Not ready
- **WHEN** the user runs `orch approve U` for a ticket without `ready-to-merge`
- **THEN** the command prints that U is not ready to merge and records nothing

### Requirement: The loop merges approved tickets
At each pass, `orch run` SHALL merge every open `ready-to-merge` ticket or change epic with a valid approval, whatever the approval mode, policy decision or pipeline hold, accepting only the approved tip or orch's own base merge on it. It SHALL drop the approval after a merge, hold or send-back, keep it for a merge that waits, and drop it with a log line and a notification when the branch moved after the approval.

#### Scenario: Approved ticket merged by the loop
- **WHEN** T has an approval and `orch run` makes its next pass
- **THEN** orch runs the merge gate, merges T into the base branch, logs who approved it, and removes the approval

#### Scenario: Commit after the approval
- **WHEN** T's branch gets a new commit by an agent after `orch approve T`
- **THEN** T is not merged, the approval is removed, and T waits for a new `orch approve`

#### Scenario: Proposal held by the pipeline
- **WHEN** the proposal ticket of the `approve-proposal` step is approved with `orch approve`
- **THEN** the next pass of `orch run` merges it and the pipeline continues with `plan`
