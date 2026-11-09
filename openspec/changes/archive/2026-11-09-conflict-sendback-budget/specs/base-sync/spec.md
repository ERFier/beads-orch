## MODIFIED Requirements

### Requirement: Only branches that contain the current base are reviewed and merged
Before it creates a review, before a review run and before the merge gate, orch SHALL make sure the ticket branch contains the current base branch (the base is an ancestor of the branch head). When it does not, orch SHALL merge the base. A clean merge SHALL be committed and the step continues. A conflicting merge SHALL be aborted and the ticket sent back to its implementer with a finding naming the conflicting paths, counted as a conflict send-back.

#### Scenario: Base moved during the review
- **WHEN** `develop` gains a commit while a ticket's review is pending, and the commit does not conflict with the ticket
- **THEN** orch merges `develop` into the ticket branch before the review run, and the reviewer sees the merged branch

#### Scenario: Conflict before the merge gate
- **WHEN** an approved ticket's branch conflicts with the current `develop`
- **THEN** the ticket is sent back to its implementer with the conflicting paths, and `conflict_sendbacks` is counted while `sendbacks` is not
