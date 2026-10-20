## MODIFIED Requirements

### Requirement: orch picks the first available tool
For each run orch SHALL use the first tool in the role's list whose provider is not paused, except that a review ticket of a role with `cross_family = true` prefers a tool of another family (cross-family-review). A switch to another tool than the ticket's last run used SHALL be a fresh run in the same worktree, SHALL NOT count an attempt, and SHALL be logged with both tool names.

#### Scenario: Preferred provider paused
- **WHEN** a role has `tools = ["claude-opus", "codex"]` and `anthropic` is paused
- **THEN** orch runs the ticket with `codex` and logs the switch from `claude-opus` to `codex`

#### Scenario: Quota in the middle of a ticket
- **WHEN** a work run with `claude-opus` hits a session limit and the role lists `codex` second
- **THEN** the next run of that ticket uses `codex` in the same worktree, and the attempt count is unchanged
