# agent-strategies Specification

## Purpose
Describes how orch talks to each coding-agent CLI: which strategy and provider a tool has, how a run gets a session id and is resumed, which environment the strategy adds, and how agent output may be matched.

## Requirements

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

### Requirement: Invalid tool keys stop the configuration from loading
orch SHALL reject a configuration whose tool sets `agent` to an unknown strategy name, sets `agent` or `provider` to a non-string or empty value, or uses the `claude-code` strategy with a command that already contains `--session-id`, `--resume`, `-r`, `--continue` or `-c`. The error SHALL name the tool and the key; at start orch SHALL exit 2, and a reload SHALL keep the previous configuration.

#### Scenario: Unknown strategy
- **WHEN** a tool sets `agent = "cursor"`
- **THEN** `orch run` exits 2 naming the tool and `agent`

#### Scenario: Session flag in the command
- **WHEN** a `claude-code` tool's command contains `--resume`
- **THEN** `orch run` exits 2 naming the tool

#### Scenario: Reload with an unknown strategy
- **WHEN** `orch.toml` is edited to an unknown strategy while orch runs
- **THEN** orch logs `config reload failed` and keeps dispatching with the previous configuration

### Requirement: Plugins can register strategies
A plugin SHALL be able to register a strategy under a new name. A registered name SHALL be usable as a tool's `agent` value. Registering a name twice SHALL replace the earlier strategy, as for run kinds.

#### Scenario: Plugin strategy
- **WHEN** a plugin registers a strategy `my-agent` and a tool sets `agent = "my-agent"`
- **THEN** the configuration loads and runs of that tool use the plugin's strategy

### Requirement: Each run gets a session id
orch SHALL choose a new session id (a UUID) for every agent run. For a strategy that supports sessions, orch SHALL pass it to the agent; for `claude-code` as `--session-id <uuid>` appended to the command. orch SHALL log the session id with the run's start line and keep the last one per ticket in its state.

#### Scenario: Claude run
- **WHEN** orch starts a work run with a `claude-code` tool
- **THEN** the command ends with `--session-id` and a UUID, and the log line `starting <tool>` names that UUID

#### Scenario: Generic run
- **WHEN** orch starts a run with a `generic` tool
- **THEN** the command is the configured command with `{prompt}` filled in and no flag added

### Requirement: A run can be resumed
A strategy that supports resume SHALL continue the earlier run's session; for `claude-code` with `--resume <uuid>` and the continuation message as the prompt. The resumed run SHALL run in the same working directory with the same environment as the earlier run and SHALL get its own log file.

#### Scenario: Claude continuation
- **WHEN** orch continues a `claude-code` run with session id `S`
- **THEN** the command contains `--resume S`, does not contain `--session-id`, and its prompt is orch's fixed continuation message, not the ticket text

### Requirement: Strategies add a fixed environment
A strategy MAY add environment variables to its runs; the values SHALL be fixed by the strategy, never taken from ticket text or agent output. The `claude-code` strategy SHALL set `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`. The variables SHALL be applied after the agent environment scrub and before orch's own `ORCH_*` variables, which they SHALL NOT override.

#### Scenario: Background tasks off
- **WHEN** a `claude-code` tool runs
- **THEN** the agent's environment contains `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`

### Requirement: Agent output is matched only in fixed places
A strategy SHALL recognise failure messages only on the first and last non-empty line of the run's standard output and standard error, with anchored patterns of messages that were observed from that agent. orch SHALL NOT execute, evaluate or pass on matched text as an argument. A detail text derived from it SHALL be at most 300 characters with control characters replaced.

#### Scenario: Message in the middle of the output
- **WHEN** a run's output contains `You've hit your session limit` on a line that is neither the first nor the last non-empty line
- **THEN** the run is not classified as `quota`

#### Scenario: Claude message after other output
- **WHEN** a `claude-code` run's standard output has several non-empty lines and the last one is `You've hit your session limit · resets 4:20pm (Europe/Berlin)`
- **THEN** the run is not classified as `quota`, because the `claude-code` strategy accepts its limit and network messages only as the sole non-empty line of standard output, as observed

#### Scenario: Message with a result file
- **WHEN** a run prints a recognised limit message but leaves a valid result file
- **THEN** orch processes the result and pauses nothing

#### Scenario: Overlong line
- **WHEN** the matched line is 5000 characters long and contains a tab
- **THEN** the stored detail has at most 300 characters and no tab

### Requirement: Tools name their model family and model
A tool SHALL accept the optional string keys `family` and `model`. `family` SHALL default to `claude` for `claude-code`, to `gpt` for `codex`, and be unset otherwise; `model` SHALL have no default. `model` SHALL be informational; `family` SHALL be used only by the tool choice of cross-family reviews and by the role catalog. A non-string or empty value SHALL be a configuration error naming the tool and the key.

#### Scenario: Defaults
- **WHEN** a `claude` tool and a `codex` tool set neither key
- **THEN** `orch status` lists them with the families `claude` and `gpt` and no model

#### Scenario: Invalid value
- **WHEN** a tool sets `family = 3`
- **THEN** `orch run` exits 2 naming the tool and `family`

### Requirement: A codex command cannot resume a session
For a tool with the `codex` strategy (`agent = "codex"`, or no `agent` key and the program `codex`), orch SHALL reject a configuration whose `cmd` has an element exactly equal to `resume` or `--last`; substrings, `=` forms, prompt text and other letter case do not count. The error SHALL name the tool; at start orch SHALL exit 2 before any `bd` write, and a reload SHALL keep the previous tools. Other strategies SHALL load the same command. (REQ-91)

#### Scenario: Resume form at start
- **WHEN** a tool with `agent = "codex"` has a `cmd` with the element `resume` or `--last` and `orch run --once` starts
- **THEN** orch exits 2 naming the tool and the element, and makes no `bd` write

#### Scenario: Codex program without agent key
- **WHEN** a tool has no `agent` key and its `cmd` is `["codex", "exec", "resume", "--last", "{prompt}"]`
- **THEN** the configuration is refused as for `agent = "codex"`

#### Scenario: Not a resume element
- **WHEN** a codex tool's `cmd` holds `resumed`, `--last=1`, `Resume`, `--LAST` or the words in the prompt text
- **THEN** the configuration loads

#### Scenario: Other strategies
- **WHEN** a tool with `agent = "generic"` or `agent = "claude-code"` has a `cmd` with the element `resume`, or a `generic` tool has `--last`
- **THEN** the configuration loads

#### Scenario: Reload with a resume form
- **WHEN** a running orch reloads a configuration that adds `--last` to a codex tool
- **THEN** it logs `config reload failed` naming the element, and the next run uses the previous command
