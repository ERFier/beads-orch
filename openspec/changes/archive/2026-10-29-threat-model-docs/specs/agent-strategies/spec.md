## ADDED Requirements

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
