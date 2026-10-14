# Spec Delta

## MODIFIED Requirements

### Requirement: Tickets of a paused provider wait
While a provider is paused, orch SHALL NOT start runs with tools of that provider. A ticket SHALL wait only when every tool of its role uses a paused provider; it SHALL then stay `open` and SHALL NOT get `needs-human`. Roles with an available tool and merges SHALL continue. When a pause ends, the waiting tickets SHALL be dispatched again without manual action.

#### Scenario: Other provider continues
- **WHEN** `anthropic` is paused and a ready ticket's role uses a tool with provider `qwen`
- **THEN** orch dispatches that ticket

#### Scenario: Pause ends
- **WHEN** the pause of `anthropic` ends while orch runs
- **THEN** orch logs that the provider is available again and dispatches its waiting tickets on the next loop pass

#### Scenario: Role with an alternative
- **WHEN** `anthropic` is paused and a ready ticket's role has `tools = ["claude-opus", "codex"]`
- **THEN** orch dispatches that ticket with `codex`

#### Scenario: All tools paused
- **WHEN** `anthropic` and `openai` are paused and a role has `tools = ["claude-opus", "codex"]`
- **THEN** its tickets stay `open` without `needs-human`
