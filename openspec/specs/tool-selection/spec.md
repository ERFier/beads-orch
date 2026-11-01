# tool-selection Specification

## Purpose
Defines how a role names several equivalent tools and how orch picks the tool for each run, so that work continues on another provider while one is paused.

## Requirements

### Requirement: A role can list several tools
A role SHALL accept `tools`, a non-empty ordered list of tool names, preferred tool first. A role with `tool = "x"` SHALL behave as `tools = ["x"]`. A role that sets both keys, an empty list, or a name that is not a defined tool SHALL be a configuration error naming the role: exit 2 at start, and a reload keeps the previous configuration.

#### Scenario: Single tool keeps working
- **WHEN** a role sets `tool = "claude-opus"`
- **THEN** its runs use `claude-opus` as before this change

#### Scenario: Both keys
- **WHEN** a role sets `tool = "claude-opus"` and `tools = ["codex"]`
- **THEN** `orch run` exits 2 naming the role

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

### Requirement: A ticket stays with its tool while it is available
When a ticket's last run used a tool of its role whose provider is not paused, orch SHALL use that tool again for the ticket's next run, even if an earlier tool in the list has become available, so a continuation can resume the same session.

#### Scenario: Preferred provider back
- **WHEN** a ticket's last run used `codex` because `anthropic` was paused, and `anthropic` is available again
- **THEN** the ticket's next run uses `codex`, while new tickets of the role use `claude-opus`

### Requirement: The tool that ran is named
The commit of a work run SHALL carry the co-author trailer of the tool that actually ran. The start log line SHALL name the tool and, when set, its `family`, `model` and `tier`.

#### Scenario: Trailer after a switch
- **WHEN** a ticket's role lists `claude-opus` first but the run used `codex`
- **THEN** its commit carries the trailer configured for `codex`

#### Scenario: Tier in the start line
- **WHEN** a run starts with tool `claude-haiku`, which sets `model = "haiku"` and `tier = "small"`
- **THEN** the start log line names `claude-haiku`, `haiku` and `tier small`

### Requirement: Preflight checks every listed tool
The preflight at the start of `orch run` SHALL check the program of every tool listed by any role, in the same way as it checks single tools.

#### Scenario: Missing second tool
- **WHEN** a role lists `["claude-opus", "codex"]` and the `codex` program is not installed
- **THEN** `orch run` stops at preflight naming the tool `codex` and the role
