## MODIFIED Requirements

### Requirement: Tools name their model family and model
A tool SHALL accept the optional string keys `family` and `model`. `family` SHALL default to `claude` for `claude-code`, to `gpt` for `codex`, and be unset otherwise; `model` SHALL have no default. `model` SHALL be informational; `family` SHALL be used only by the tool choice of cross-family reviews and by the role catalog. A non-string or empty value SHALL be a configuration error naming the tool and the key.

#### Scenario: Defaults
- **WHEN** a `claude` tool and a `codex` tool set neither key
- **THEN** `orch status` lists them with the families `claude` and `gpt` and no model

#### Scenario: Invalid value
- **WHEN** a tool sets `family = 3`
- **THEN** `orch run` exits 2 naming the tool and `family`
