## MODIFIED Requirements

### Requirement: The planner prompts list the configured roles
orch SHALL fill the placeholder `$ROLES` with one line per listed role, in configuration order, naming `role:<name>`, its description, its `tier` and `needs` when set, and its tools with their family, model and tier when known. The bundled `planner.md` and `replanner.md` SHALL use `$ROLES` instead of a fixed list of implementation roles, SHALL keep their first lines, and SHALL tell the planner to split work so that as much as is reasonable fits the smallest-scope role.

#### Scenario: Description and tools shown
- **WHEN** role `impl-simple` sets `description = "Small local changes"` and `tools = ["claude-sonnet"]`, a `claude` tool with `model = "sonnet"`
- **THEN** the rendered planner prompt contains a line with `role:impl-simple`, `Small local changes`, `claude-sonnet`, `claude` and `sonnet`

#### Scenario: Workspace adds a role
- **WHEN** a workspace defines a work role `impl-docs` with a description
- **THEN** the rendered planner and replanner prompts list `role:impl-docs` without a prompt override

#### Scenario: No local-model claim
- **WHEN** the bundled planner prompt is rendered for a role `impl-simple` without a `description`
- **THEN** its line does not contain `local model`

#### Scenario: Tier shown
- **WHEN** role `impl-simple` sets `tier = "small"` and its derived tools are `claude-haiku` and `codex-luna`, both with tier `small`
- **THEN** its line in the rendered planner prompt contains `tier small`, `claude-haiku` and `codex-luna`

#### Scenario: Aim for the smallest-scope role
- **WHEN** the bundled planner and replanner prompts are rendered
- **THEN** each contains, after the role list, `Prefer the smallest-scope role that fits` and `two self-contained tickets beat one big one`, and no `role:impl-` text outside the role list

### Requirement: Bundled default descriptions
orch SHALL ship default descriptions for the roles `arch`, `security-arch`, `impl-simple`, `impl-complex`, `impl-codex`, `test` and `plan`, used when such a role sets no `description`. The `orch init` templates SHALL set these texts as `description` keys. A configured `description` SHALL replace the default. The `impl-simple` default and the planner's ticket `Context` line SHALL ask for the files and functions to change by name, never for pasted code.

#### Scenario: Existing configuration
- **WHEN** a workspace's `orch.toml` defines the seven roles without `description`
- **THEN** the rendered planner prompt lists all seven with the bundled texts

#### Scenario: Configured text wins
- **WHEN** role `impl-codex` sets `description = "Scripts only"`
- **THEN** its line in the rendered planner prompt contains `Scripts only` and not the bundled text

#### Scenario: Template
- **WHEN** `orch init` writes `orch.toml`
- **THEN** each of its work and plan roles has a `description` key

#### Scenario: Small role asks for names
- **WHEN** the planner prompt is rendered for a role `impl-simple` without a `description`
- **THEN** its line contains `exact signatures`, `the files and functions to change named` and `no decisions needed`, and no line of the prompt contains `pasted` or `mandatory for small-model roles`

#### Scenario: Templates match the default
- **WHEN** `orch init` writes `orch.toml` or the workspace template
- **THEN** the `description` of `[roles.impl-simple]` equals the bundled `impl-simple` default
