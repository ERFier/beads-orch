# model-tiers Specification

## Purpose
TBD - created by archiving change model-tiers. Update Purpose after archive.

## Requirements

### Requirement: Tools declare a tier and capabilities
A tool SHALL accept `tier`, one of `small`, `standard` and `frontier` in that order, and `capabilities`, a list of at most 16 distinct tokens matching `^[a-z][a-z0-9-]{0,31}$`. Both SHALL be optional; a tool without `tier` SHALL be used only where a role lists it. Any other value SHALL be a configuration error naming the tool and the key: exit 2 at start, and a reload keeps the previous configuration. (REQ-454)

#### Scenario: Unknown tier
- **WHEN** a tool sets `tier = "large"`
- **THEN** `orch run` exits 2 naming the tool and `tier`

#### Scenario: Malformed capability
- **WHEN** a tool sets `capabilities = ["Read Only"]`
- **THEN** `orch run` exits 2 naming the tool and `capabilities`

#### Scenario: Tool without tier
- **WHEN** tool `qwen` sets no `tier` and role `impl-x` sets `tools = ["qwen"]`
- **THEN** `impl-x` runs with `qwen` as before this change, and no role with `tier` gets `qwen`

### Requirement: Roles request a tier and capabilities
A role SHALL accept `tier`, one of the three tiers, and `needs`, a capability list as for tools, allowed only with `tier`. A tool SHALL meet the need when its tier equals the role's tier (for kind `review`: that tier or higher) and its `capabilities` contain every entry of `needs`. A bad value, `needs` without `tier`, a listed tool that misses the need, or a need no tool meets SHALL be a configuration error naming the role. (REQ-455)

#### Scenario: Need nobody meets
- **WHEN** role `impl-simple` sets `tier = "small"` and `needs = ["local"]` and no tool of tier `small` has the capability `local`
- **THEN** `orch run` exits 2 naming `impl-simple`

#### Scenario: Listed tool on another tier
- **WHEN** role `impl-simple` sets `tier = "small"` and `tools = ["claude-sonnet"]`, and `claude-sonnet` has `tier = "standard"`
- **THEN** `orch run` exits 2 naming `impl-simple` and `claude-sonnet`

#### Scenario: Needs without tier
- **WHEN** role `rank` sets `needs = ["read-only"]` and no `tier`
- **THEN** `orch run` exits 2 naming `rank` and `needs`

#### Scenario: Reload with an invalid tier
- **WHEN** `orch.toml` is edited while orch runs so that a role sets `tier = 2`
- **THEN** orch logs `config reload failed` and keeps the previous configuration

### Requirement: orch derives a role's tools from its need
For a role with `tier`, the tool list SHALL be its listed `tool` or `tools`, then every other tool meeting its need in `[tools]` order; for kind `review` it SHALL be ordered by tier, lowest first, keeping that order within a tier. At each choice a derived tool whose program does not resolve SHALL be skipped; a listed tool SHALL be chosen as before. A role without `tier` SHALL keep its tool list. (REQ-456)

#### Scenario: Tier only
- **WHEN** role `impl-simple` sets `tier = "small"`, and `[tools]` defines `claude-haiku` and `codex-luna` with tier `small` and `claude-sonnet` with tier `standard`
- **THEN** its tickets run with `claude-haiku`, and with `codex-luna` while `anthropic` is paused

#### Scenario: Listed tool preferred
- **WHEN** the same role also sets `tools = ["codex-luna"]`
- **THEN** its tickets run with `codex-luna`, and with `claude-haiku` while `openai` is paused

#### Scenario: Local model used when installed
- **WHEN** tool `qwen` with tier `small` comes first in `[tools]`, role `impl-simple` sets `tier = "small"` and the program `opencode` does not resolve
- **THEN** new tickets of the role run with `claude-haiku`, and after `opencode` is installed new tickets run with `qwen` without a reload

#### Scenario: No higher tier for work roles
- **WHEN** every provider of the `small` tools is paused and role `impl-simple` sets `tier = "small"`
- **THEN** its ready tickets wait as for any paused tool list, and no `standard` tool runs them

#### Scenario: Role without tier
- **WHEN** role `impl-complex` sets `tools = ["claude-sonnet", "codex-terra"]` and no `tier`, and other tools have tiers
- **THEN** its tickets choose between exactly those two tools as before this change

### Requirement: Reviews run at the implementer's tier or higher
For a review ticket of a role with `tier`, the floor SHALL be the tier of the reviewed ticket's last tool when known and not below the role's tier, else the role's tier. orch SHALL keep the review ticket's own last tool while available, else take the first available tool at or above the floor, of another family first with `cross_family = true`, else any. A choice below the floor or in the implementer's family SHALL be logged; the review SHALL NOT be held. (REQ-457)

#### Scenario: Frontier implementation, standard review role
- **WHEN** a ticket's last run used `codex` (tier `frontier`, family `gpt`) and its review role sets `tier = "standard"` and `cross_family = true`, with `claude-sonnet` and `codex-terra` at `standard` and `claude-opus` at `frontier`
- **THEN** the review ticket runs with `claude-opus`

#### Scenario: Standard implementation
- **WHEN** a ticket's last run used `claude-sonnet` (tier `standard`) and the same review role reviews it
- **THEN** the review ticket runs with `codex-terra`

#### Scenario: Other family paused
- **WHEN** a ticket's last run used `claude-sonnet`, the same review role reviews it and `openai` is paused
- **THEN** the review ticket runs with `claude-sonnet`, and the log names the review ticket, the role and `outside family claude`

#### Scenario: Implementer unknown
- **WHEN** a review ticket of the same role has no reviewed ticket with a recorded last tool
- **THEN** it runs with the first available tool of the role's tier `standard`

### Requirement: Preflight and doctor check tier roles
For a role with `tier`, the doctor check `programs`, and with it the preflight of `orch run`, SHALL report a derived tool whose program does not resolve as `warn`, and SHALL fail naming the role only when no tool of the role resolves. A listed tool whose program does not resolve SHALL fail as before. (REQ-458)

#### Scenario: Missing local model
- **WHEN** role `impl-simple` sets `tier = "small"`, derived tool `qwen`'s program does not resolve and `claude-haiku`'s does
- **THEN** `orch doctor` shows a `warn` line naming `qwen` and `impl-simple`, and `orch run` starts

#### Scenario: Nothing resolves
- **WHEN** no program of any tool of role `impl-simple` with `tier = "small"` resolves
- **THEN** `orch run` stops at preflight naming `impl-simple`

### Requirement: The tier selection is registered as a feature
orch SHALL register the feature `model-tiers` with the keys `tools.*.tier` and `roles.*.tier`. It SHALL apply when any tool sets `tier` and SHALL count as configured when any role sets `tier`. (REQ-459)

#### Scenario: Tiers without a role using them
- **WHEN** tools set `tier` and no role sets `tier`
- **THEN** `orch doctor` shows a `warn` line of `config-coverage` naming `model-tiers`

#### Scenario: Tiers not used
- **WHEN** no tool sets `tier`
- **THEN** no line of `config-coverage` names `model-tiers`, and its `ok` line counts it as not applicable
