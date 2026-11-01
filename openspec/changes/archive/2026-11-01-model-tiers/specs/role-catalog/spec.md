## MODIFIED Requirements

### Requirement: The planner prompts list the configured roles
orch SHALL fill the placeholder `$ROLES` with one line per listed role, in configuration order, naming `role:<name>`, its description, its `tier` and `needs` when set, and its tools with their family, model and tier when known. The bundled `planner.md` and `replanner.md` SHALL use `$ROLES` instead of a fixed list of implementation roles and SHALL keep their first lines.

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
