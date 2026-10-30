## MODIFIED Requirements

### Requirement: Shipped gate examples name several languages
The bundled planner prompt's description of `test_commands` and the bundled `orch.toml` templates SHALL show test command examples for at least Python, Go, TypeScript, Rust and Java, never only one runner. The planner prompt SHALL tell the planner to write each `test_commands` entry in the runner of the repo's `test_command`. The planner prompt's first line SHALL stay unchanged. (REQ-380)

#### Scenario: Planner examples
- **WHEN** the bundled planner prompt is rendered
- **THEN** its `test_commands` description names `pytest`, `go test`, `vitest`, `cargo test` and `mvn`, and the prompt tells the planner to use the repo's test runner

#### Scenario: Template examples
- **WHEN** `orch init` and `orch init --workspace` write `orch.toml`
- **THEN** each file loads, and its comments name `pytest`, `go test`, `vitest`, `cargo` and `mvn`

#### Scenario: Role marker kept
- **WHEN** the planner prompt's examples change
- **THEN** its first line is unchanged and the end-to-end tests with the fake agent pass
