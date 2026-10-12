# workspace-config Specification

## Purpose
Defines how the dispatcher reads the workspace structure from `orch.toml`, which workspace mode follows from it, and which configurations it rejects at load time.

## Requirements

### Requirement: Workspace mode from the system repo's level
The workspace SHALL be in single-repo mode when the repo named by `[workspace] system_repo` has `level = "repo"`. Otherwise it SHALL be in multi-repo mode. The mode SHALL need no configuration key beyond the existing ones.

#### Scenario: Single-repo config
- **WHEN** `orch.toml` defines one repo `widget` with `level = "repo"` and `system_repo = "widget"`
- **THEN** the dispatcher runs in single-repo mode

#### Scenario: Existing multi-repo config
- **WHEN** the system repo has `level = "system"`
- **THEN** the dispatcher runs in multi-repo mode with unchanged behavior

### Requirement: Single-repo mode requires exactly one repo
If the system repo has `level = "repo"` and `[repos]` defines more than one repo, every `orch` command that loads the config SHALL exit with status 2 and an error that names the system repo and explains the fix, before any `bd` write. A running dispatcher that reloads such a config SHALL log `config reload failed` and keep its previous configuration.

#### Scenario: Misconfigured workspace
- **WHEN** `system_repo = "a"`, repo `a` has `level = "repo"`, and repo `b` also exists
- **THEN** `orch status` exits with status 2 and an error that names `a` and says to set `level = "system"` or remove the other repos
- **AND** the fake `bd` call log has no write

#### Scenario: Reload of a misconfigured workspace
- **WHEN** a running dispatcher with a valid single-repo config reloads an `orch.toml` that adds a second repo while the system repo keeps `level = "repo"`
- **THEN** the log contains `config reload failed`
- **AND** the dispatcher keeps the previous configuration

### Requirement: System roles optional in single-repo mode
In single-repo mode, a config SHALL NOT need to define the roles `system-plan`, `system-arch`, `system-security-arch`, `answer-system`, `system-spec-archive` or `delegate`. Planning, review, answers and security follow-ups SHALL work with the repo roles alone.

#### Scenario: OpenSpec change from plan to archive without system roles
- **WHEN** a single-repo workspace whose config defines only repo-level roles runs `orch plan --change add-json-export` without `--repo`, and the dispatcher runs until nothing is ready
- **THEN** the plan ticket is labeled `role:plan`
- **AND** every spec task is implemented, reviewed and merged into the base branch
- **AND** the archive ticket is labeled `role:spec-archive` and closed, and the living spec on the base branch contains the change's requirements
- **AND** no ticket is left with a role label that no configured role matches
