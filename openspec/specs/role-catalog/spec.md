# role-catalog Specification

## Purpose
TBD - created by archiving change role-routing. Update Purpose after archive.

## Requirements

### Requirement: Roles carry an optional description
A role SHALL accept `description`, a string of 1 to 500 characters without control characters, and `plannable`, a boolean defaulting to true. Any other value SHALL be a configuration error naming the role and the key: exit 2 at start, and a reload keeps the previous configuration.

#### Scenario: Description too long
- **WHEN** a role sets a `description` of 501 characters
- **THEN** `orch run` exits 2 naming the role and `description`

#### Scenario: Description with a newline
- **WHEN** a role's `description` contains a newline
- **THEN** `orch run` exits 2 naming the role and `description`

#### Scenario: Reload with an invalid plannable value
- **WHEN** `orch.toml` is edited while orch runs so that a role sets `plannable = "no"`
- **THEN** orch logs `config reload failed` and keeps the previous configuration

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

### Requirement: Which roles the catalog lists
`$ROLES` SHALL list a role only when its kind is `work` or `plan`, its level equals the rendered repo's level, `plannable` is true, it is no repo's pipeline `propose_role` and no repo's `integration_conflict_role`, it has a `description` or a bundled default, and the program of at least one of its tools resolves. Without any listed role it SHALL render `- (no plannable roles configured)`.

#### Scenario: Review and replan roles left out
- **WHEN** the configuration defines roles `review` (kind `review`) and `replan` (kind `replan`)
- **THEN** the rendered planner prompt contains neither `role:review` nor `role:replan`

#### Scenario: Role hidden from the planner
- **WHEN** role `impl-complex` sets `plannable = false`
- **THEN** the rendered planner prompt does not contain `role:impl-complex`, and escalation to `impl-complex` still works

#### Scenario: Proposer left out
- **WHEN** a repo's pipeline uses `propose_role = "propose"` and role `propose` has kind `work`
- **THEN** the rendered planner prompt does not contain `role:propose`

#### Scenario: Merge resolver left out
- **WHEN** a repo sets `integration_conflict_role = "merge-resolve"` and role `merge-resolve` has kind `work` and a `description`
- **THEN** the rendered planner prompt does not contain `role:merge-resolve`

#### Scenario: Tool program missing after a reload
- **WHEN** a reload adds role `impl-codex` whose only tool's program does not resolve on `PATH`
- **THEN** the next rendered planner prompt does not contain `role:impl-codex`

#### Scenario: Unknown role without description
- **WHEN** a work role `impl-x` sets no `description` and has no bundled default
- **THEN** the rendered planner prompt does not contain `role:impl-x`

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

### Requirement: Doctor warns about role configurations
`orch doctor` SHALL register the checks `role-catalog` and `role-escalation` (scope `host`), which report `warn`, never `fail`. `role-escalation` SHALL warn when a role's `escalate_to` target has the same tools, prompt and notes. `role-catalog` SHALL warn about a plannable role without any description, about a `cross_family` review role whose tools share one family, and about one with `tier` that has no tool of another family at the tier of a reviewed role's tool.

#### Scenario: Escalation that is only a retry
- **WHEN** `impl-simple` escalates to `impl-complex` and both have `tools = ["claude-sonnet"]`, `prompt = "worker.md"` and `notes = "implementer"`
- **THEN** `orch doctor` shows `role-escalation` as `warn` naming both roles, and exits 0 if no other check fails

#### Scenario: Different tools
- **WHEN** `impl-complex` uses `claude-opus` while `impl-simple` uses `claude-sonnet`
- **THEN** `role-escalation` shows `ok`

#### Scenario: Cross-family review without a second family
- **WHEN** review role `review` sets `cross_family = true` and lists only `claude` tools
- **THEN** `role-catalog` shows `warn` naming `review`

#### Scenario: Cross-family tier not reachable
- **WHEN** work role `impl-codex` uses `codex` (family `gpt`, tier `frontier`) and sets `review_role = "review"`, and `review` sets `cross_family = true` and `tier = "standard"` while the only `frontier` tool is `codex`
- **THEN** `role-catalog` shows `warn` naming `review`, `impl-codex`, `gpt` and `frontier`
