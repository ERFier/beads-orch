## MODIFIED Requirements

### Requirement: The integration branch follows the base branch
Before it creates a ticket worktree of a change and before it merges a ticket into the integration branch, orch SHALL merge the base branch into the integration branch when it does not contain it, except that the merge before a worktree SHALL be skipped and logged while a merge into that integration branch runs. A clean merge SHALL be committed. A conflict SHALL leave the integration branch unchanged and hold the change's tickets from dispatch and merging, by `needs-human` on the epic or a resolution ticket.

#### Scenario: Another change landed
- **WHEN** `develop` gained a change merge and the next ticket of change `x` starts
- **THEN** `feature/x` contains that merge before the ticket's worktree is created

#### Scenario: Conflict with the base
- **WHEN** merging `develop` into `feature/x` conflicts in a repo without `integration_conflict_role`
- **THEN** no ticket of `x` is dispatched or merged, the epic of `x` gets `needs-human` naming the paths, and `feature/x` is unchanged

#### Scenario: Conflict with the base and a resolver role
- **WHEN** merging `develop` into `feature/x` conflicts in a repo with `integration_conflict_role = "merge-resolve"`
- **THEN** `feature/x` is unchanged, no ticket of `x` other than the new resolution ticket is dispatched or merged, and the epic of `x` has no `needs-human`

#### Scenario: Merge into the integration branch runs
- **WHEN** `max_parallel = 2`, ticket A of change `x` runs its merge gate into `feature/x`, `develop` gained a change merge after A's merge synced `feature/x`, and ticket B of `x` starts
- **THEN** orch logs `B: feature/x is merging; base merge left to its merges`, B's worktree is created from `feature/x` as it is, and A merges into `feature/x` without a second merge gate
