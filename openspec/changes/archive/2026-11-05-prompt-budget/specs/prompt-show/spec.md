## ADDED Requirements

### Requirement: orch prompts show prints sizes, cuts and the budget
`orch prompts show --ticket T` SHALL apply the budget of one tool of the ticket's role: `--tool`, else the ticket's last tool if it is one of the role's tools, else the role's first tool. Each part header SHALL show its bytes and estimated tokens, and for a cut part its original bytes. A last line SHALL show the total against the budget, tool, `context_tokens` and share. `--json` SHALL hold the same values. (REQ-531)

#### Scenario: Cut notes shown
- **WHEN** ticket `app-24` has 230510 bytes of notes and `orch prompts show --ticket app-24` runs
- **THEN** the ticket-notes header names its bytes, its estimated tokens and `cut from 230510 B`, the shown notes start with the marker, and the last line names the start tokens, the budget and the tool

#### Scenario: JSON fields
- **WHEN** `orch prompts show --ticket app-24 --json` runs
- **THEN** every part has `bytes`, `tokens` and `cut`, the ticket-notes part has `cut.bytes` 230510, and the top-level `budget` has `tool`, `context_tokens`, `share_pct` and `tokens`

#### Scenario: Tool not of the role
- **WHEN** `orch prompts show --ticket app-24 --tool codex` runs and `codex` is not a tool of the ticket's role
- **THEN** it exits 2 and lists the role's tools

#### Scenario: Same cut as the run
- **WHEN** a work run of `app-24` with `claude-haiku` and `orch prompts show --ticket app-24 --tool claude-haiku --json` see the same configuration, state and Beads data
- **THEN** the joined `text` fields equal the run's prompt with only the run-time placeholders left literal, including every marker
