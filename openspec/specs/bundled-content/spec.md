# bundled-content Specification

## Purpose
Keeps what the package ships besides code (role prompts and configuration templates) neutral, so it works for any project and leaks no details of a particular project or company.

## Requirements

### Requirement: No project-specific names in shipped content
Bundled prompts, bundled configuration templates, bundled skills, the files `orch init` writes in both modes, and the output of `orch spec-context` in both formats SHALL NOT contain names of a particular project, product or company. Examples SHALL use neutral placeholders.

#### Scenario: Guard test over shipped content
- **WHEN** the test suite runs
- **THEN** it scans every file under the bundled `prompts/`, `templates/` and `skills/` directories, the output of `orch init` and `orch init --workspace`, and the output of `orch spec-context --format speckit` and `--format openspec` for a neutral configuration, case-insensitively, for a denylist of known project-specific names
- **AND** it fails, naming the file and the match, if any of them is found

#### Scenario: Denylist covers the leaked names
- **WHEN** the guard test's denylist is inspected
- **THEN** it contains at least `csaf`, `kunbus`, `apt-inventory` and `package_finder`

### Requirement: Neutral examples in user-facing docs
The README and the module docstrings that describe ticket syntax SHALL use placeholder repo names in their examples.

#### Scenario: README setup example
- **WHEN** a user reads the README's workspace setup and usage examples
- **THEN** the repo names shown are placeholders, such as `my-system` and `my-app`, not real repos

### Requirement: Prompt role markers unchanged
Neutralising a prompt SHALL NOT change its first line, because that line identifies the role.

#### Scenario: Edited prompt keeps its first line
- **WHEN** `system-security-architect.md` is edited to remove project-specific examples
- **THEN** its first line is unchanged
- **AND** the existing end-to-end tests with the fake agent pass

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
