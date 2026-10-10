# Spec Delta

## Purpose

Defines how the dispatcher reads the workspace structure from `orch.toml`, which workspace mode follows from it, and which configurations it rejects at load time.

## ADDED Requirements

### Requirement: Workspace mode from the system repo's level
The workspace SHALL be in single-repo mode when the repo named by `[workspace] system_repo` has `level = "repo"`. Otherwise it SHALL be in multi-repo mode. The mode SHALL need no configuration key beyond the existing ones.

#### Scenario: Single-repo config
- **WHEN** `orch.toml` defines one repo `widget` with `level = "repo"` and `system_repo = "widget"`
- **THEN** the dispatcher runs in single-repo mode

#### Scenario: Existing multi-repo config
- **WHEN** the system repo has `level = "system"`
- **THEN** the dispatcher runs in multi-repo mode with unchanged behavior

### Requirement: Single-repo mode requires exactly one repo
If the system repo has `level = "repo"` and `[repos]` defines more than one repo, every `orch` command that loads the config SHALL exit with an error that names the system repo and explains the fix.

#### Scenario: Misconfigured workspace
- **WHEN** `system_repo = "a"`, repo `a` has `level = "repo"`, and repo `b` also exists
- **THEN** `orch status` exits non-zero with an error that names `a` and says to set `level = "system"` or remove the other repos

### Requirement: System roles optional in single-repo mode
In single-repo mode, a config SHALL NOT need to define the roles `system-plan`, `system-arch`, `system-security-arch`, `answer-system`, `system-spec-archive` or `delegate`. Planning, review, answers and security follow-ups SHALL work with the repo roles alone.

#### Scenario: OpenSpec change from plan to archive without system roles
- **WHEN** a single-repo workspace whose config defines only repo-level roles runs `orch plan --change add-json-export` without `--repo`, and the dispatcher runs until nothing is ready
- **THEN** the plan ticket is labeled `role:plan`
- **AND** every spec task is implemented, reviewed and merged into the base branch
- **AND** the archive ticket is labeled `role:spec-archive` and closed, and the living spec on the base branch contains the change's requirements
- **AND** no ticket is left with a role label that no configured role matches

### Requirement: Generated single-repo configuration defines no system roles
The configuration `orch init` writes by default SHALL define no role named `system-plan`, `system-arch`, `system-security-arch`, `system-spec-archive`, `answer-system` or `delegate`, and SHALL still load in single-repo mode.

#### Scenario: Init output
- **WHEN** a user runs `orch init` in a repo
- **THEN** the written `orch.toml` contains none of those role tables
- **AND** it loads in single-repo mode
