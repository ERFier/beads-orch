## ADDED Requirements

### Requirement: Init prints the detected inventory as JSON
`orch init --detect --json` SHALL write no file and print one JSON object for the current directory with `base_branch` and `test_command` (each `value` and `detected`), `beads`, `spec_formats`, `decision_sources` (existing paths among a fixed list) and `agent_programs` (whether each registered strategy's program resolves on `PATH`), starting no process except git (REQ-480). `--detect` or `--json` alone SHALL exit 2.

#### Scenario: Inventory of a project
- **WHEN** the current directory is a git repo on `main` with `go.mod`, `.beads/`, `openspec/` and `docs/adr/`, and `orch init --detect --json` runs
- **THEN** stdout is one JSON object with `base_branch.value` `main`, `test_command.value` `go test ./...`, `beads` true, `spec_formats` `["openspec"]` and `decision_sources` `["docs/adr"]`, and no `orch.toml` is written

#### Scenario: Agent programs
- **WHEN** a program `claude` is on `PATH` and `codex` is not
- **THEN** `agent_programs` maps `claude` to true and `codex` to false, and neither program was started

#### Scenario: Nothing detected
- **WHEN** the directory has no marker file and no decision source
- **THEN** `test_command.detected` is false, `spec_formats` and `decision_sources` are empty lists, and it exits 0

#### Scenario: Incomplete options
- **WHEN** `orch init --detect` runs without `--json`
- **THEN** it exits 2 and writes no file
