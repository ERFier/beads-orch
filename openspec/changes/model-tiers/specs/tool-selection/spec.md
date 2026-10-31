## MODIFIED Requirements

### Requirement: orch picks the first available tool
For each run orch SHALL use the first tool in the role's list (for a role with `tier`, its derived list, model-tiers) whose provider is not paused, except that a review ticket of a role with `cross_family = true` or `tier` follows cross-family-review or model-tiers. A switch to another tool than the ticket's last run used SHALL be a fresh run in the same worktree, SHALL NOT count an attempt, and SHALL be logged with both tool names.

#### Scenario: Preferred provider paused
- **WHEN** a role has `tools = ["claude-opus", "codex"]` and `anthropic` is paused
- **THEN** orch runs the ticket with `codex` and logs the switch from `claude-opus` to `codex`

#### Scenario: Quota in the middle of a ticket
- **WHEN** a work run with `claude-opus` hits a session limit and the role lists `codex` second
- **THEN** the next run of that ticket uses `codex` in the same worktree, and the attempt count is unchanged

#### Scenario: Derived tool after a switch
- **WHEN** role `impl-simple` sets `tier = "small"`, its ticket's last run used `claude-haiku` and `anthropic` becomes paused
- **THEN** the next run of that ticket uses the derived tool `codex-luna` in the same worktree, and the switch is logged with both tool names

### Requirement: The tool that ran is named
The commit of a work run SHALL carry the co-author trailer of the tool that actually ran. The start log line SHALL name the tool and, when set, its `family`, `model` and `tier`.

#### Scenario: Trailer after a switch
- **WHEN** a ticket's role lists `claude-opus` first but the run used `codex`
- **THEN** its commit carries the trailer configured for `codex`

#### Scenario: Tier in the start line
- **WHEN** a run starts with tool `claude-haiku`, which sets `model = "haiku"` and `tier = "small"`
- **THEN** the start log line names `claude-haiku`, `haiku` and `tier small`
