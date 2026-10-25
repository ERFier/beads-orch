## MODIFIED Requirements

### Requirement: The integration branch follows the base branch
Before it creates a ticket worktree of a change and before it merges a ticket into the integration branch, orch SHALL merge the base branch into the integration branch when the integration branch does not contain it. A clean merge SHALL be committed. A conflict SHALL leave the integration branch unchanged and hold the change's tickets from dispatch and from merging. With an empty `integration_conflict_role` it SHALL label the epic `needs-human` with the conflicting paths; otherwise it SHALL create a resolution ticket.

#### Scenario: Another change landed
- **WHEN** `develop` gained a change merge and the next ticket of change `x` starts
- **THEN** `feature/x` contains that merge before the ticket's worktree is created

#### Scenario: Conflict with the base
- **WHEN** merging `develop` into `feature/x` conflicts in a repo without `integration_conflict_role`
- **THEN** no ticket of `x` is dispatched or merged, the epic of `x` gets `needs-human` naming the paths, and `feature/x` is unchanged

#### Scenario: Conflict with the base and a resolver role
- **WHEN** merging `develop` into `feature/x` conflicts in a repo with `integration_conflict_role = "merge-resolve"`
- **THEN** `feature/x` is unchanged, no ticket of `x` other than the new resolution ticket is dispatched or merged, and the epic of `x` has no `needs-human`
