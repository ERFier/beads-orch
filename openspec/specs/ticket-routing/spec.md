# ticket-routing Specification

## Purpose
Defines which role the dispatcher assigns when it creates or routes tickets for planning, questions, security follow-ups and decision documentation, both in a multi-repo workspace with a system repo and in a single-repo workspace.

## Requirements

### Requirement: Routing by repo level
The dispatcher SHALL choose a system role only for tickets in a repo whose `level` is `system`. For a repo with `level = "repo"`, it SHALL choose the corresponding repo role, even when that repo is the configured `system_repo`.

#### Scenario: Multi-repo workspace unchanged
- **WHEN** the system repo has `level = "system"` and a user runs `orch plan "X"` without `--repo`
- **THEN** a plan ticket labeled `role:system-plan` is created in the system repo

#### Scenario: Single-repo plan
- **WHEN** the only repo has `level = "repo"` and a user runs `orch plan "X"` without `--repo`
- **THEN** a plan ticket labeled `role:plan` is created in that repo

### Requirement: Security follow-ups in single-repo mode
In single-repo mode, plans for new security measures SHALL be labeled `role:plan`, and threats a security review marks as system-wide SHALL be filed in the same repo with `role:security-arch`.

#### Scenario: System-wide threat
- **WHEN** a security review in a single-repo workspace returns a new threat with `"system": true`
- **THEN** an "Update threat model" ticket labeled `role:security-arch` is created in that repo

#### Scenario: New mitigations
- **WHEN** a security architect in a single-repo workspace returns `new_mitigations`
- **THEN** a "Plan security measures" ticket labeled `role:plan` is created

### Requirement: Questions in single-repo mode
In single-repo mode, a question asked with `--answerer opus` or `--answerer system` (through `orch ask` or the agent-facing `orch-agent ask`) SHALL create a question labeled `role:answer-opus` in the repo, and SHALL NOT create a mirror question.

#### Scenario: System answerer requested
- **WHEN** an agent in a single-repo workspace runs `$ORCH ask --answerer system ...` (the `orch-agent ask` wrapper)
- **THEN** one question ticket labeled `role:answer-opus` exists
- **AND** the stored question has no mirror

### Requirement: Decision documentation in single-repo mode
In single-repo mode, a general answer SHALL produce a documentation ticket labeled `role:arch` in the repo, and the answer SHALL be attributed to "architect".

#### Scenario: General answer
- **WHEN** a question in a single-repo workspace is answered with the general flag
- **THEN** a "Document decision" ticket labeled `role:arch` is created in that repo

#### Scenario: Answer attribution
- **WHEN** an answerer in a single-repo workspace answers a question
- **THEN** the answer is recorded as given by "architect", not "system architect"

### Requirement: Delegation and reference directories by level
The dispatcher SHALL reject a work package whose target repo has `level = "system"`. For a role with `reference = "system"`, it SHALL add the system repo's snapshot as a reference directory only if the system repo has `level = "system"` and the ticket's repo is a different one.

#### Scenario: Delegate to the system level
- **WHEN** a delegate ticket in a multi-repo workspace has a `repo:` label that names the system repo
- **THEN** the ticket gets `needs-human` and no epic is created

#### Scenario: No system reference in single-repo mode
- **WHEN** a role with `reference = "system"` runs in a single-repo workspace
- **THEN** the agent gets no reference directories, and no snapshot of the repo is created

### Requirement: Existing system-role labels still run
Tickets that already carry a system role label SHALL still be dispatched if the config defines that role at a matching level, so that existing override configs keep working.

#### Scenario: Legacy override config
- **WHEN** a single-repo config defines `system-plan` with `level = "repo"`, and a ticket labeled `role:system-plan` is ready
- **THEN** the dispatcher runs it with that role
