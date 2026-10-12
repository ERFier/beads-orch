## MODIFIED Requirements

### Requirement: Generated single-repo configuration is complete
The single-repo `orch.toml` SHALL load without errors, in single-repo mode. It SHALL define the repo-level roles the dispatcher routes tickets to, every role it defines SHALL have `level = "repo"`, and every prompt it references SHALL be a bundled prompt. It SHALL define no role named `system-plan`, `system-arch`, `system-security-arch`, `system-spec-archive`, `answer-system` or `delegate`.

#### Scenario: Config loads and routes
- **WHEN** the generated `orch.toml` is loaded
- **THEN** loading succeeds and the workspace is in single-repo mode
- **AND** the roles `plan`, `replan`, `arch`, `security-arch`, `review`, `security-review`, `answer-opus` and `spec-archive` are present with `level = "repo"`
- **AND** no role has `level = "system"`
- **AND** each role's `prompt` names a bundled prompt

#### Scenario: No system-role overrides
- **WHEN** a user runs `orch init` in a repo
- **THEN** the written `orch.toml` defines none of the roles `system-plan`, `system-arch`, `system-security-arch`, `system-spec-archive`, `answer-system` or `delegate`
