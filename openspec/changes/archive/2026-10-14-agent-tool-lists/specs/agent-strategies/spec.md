# Spec Delta

## MODIFIED Requirements

### Requirement: Every tool has a strategy and a provider
Each tool SHALL have a strategy and a provider. The optional tool key `agent` SHALL name a registered strategy; it SHALL default to `claude-code` when the base name of the command's program is `claude` or `claude.exe`, to `codex` when it is `codex` or `codex.exe`, and to `generic` otherwise. The optional tool key `provider` SHALL default to `anthropic` for `claude-code`, to `openai` for `codex`, and to the tool's own name otherwise.

#### Scenario: Claude tool without new keys
- **WHEN** a tool's command is `["claude", "-p", "{prompt}", "--model", "opus"]` and it sets neither `agent` nor `provider`
- **THEN** orch uses the `claude-code` strategy and the provider `anthropic` for it

#### Scenario: Other tool without new keys
- **WHEN** a tool `qwen` has the command `["opencode", "run", "{prompt}"]` and no `agent` key
- **THEN** orch uses the `generic` strategy and the provider `qwen`

#### Scenario: Explicit generic
- **WHEN** a `claude` tool sets `agent = "generic"`
- **THEN** its runs get no session flags and no extra environment, as before this change

#### Scenario: Codex tool without new keys
- **WHEN** a tool's command is `["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "{prompt}"]`
- **THEN** orch uses the `codex` strategy and the provider `openai`, adds no session flag, and continues an unfinished run with a fresh run

## ADDED Requirements

### Requirement: Tools name their model family and model
A tool SHALL accept the optional string keys `family` and `model`. `family` SHALL default to `claude` for `claude-code`, to `gpt` for `codex`, and be unset otherwise; `model` SHALL have no default. Both SHALL be informational: no dispatch decision in this change SHALL depend on them. A non-string or empty value SHALL be a configuration error naming the tool and the key.

#### Scenario: Defaults
- **WHEN** a `claude` tool and a `codex` tool set neither key
- **THEN** `orch status` lists them with the families `claude` and `gpt` and no model

#### Scenario: Invalid value
- **WHEN** a tool sets `family = 3`
- **THEN** `orch run` exits 2 naming the tool and `family`
