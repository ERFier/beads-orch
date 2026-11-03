# workspace-init Specification

## Purpose
Defines what `orch init` writes so that a new user gets a working, project-neutral `orch.toml`: by default for the repo they are standing in, or as a multi-repo workspace skeleton on request.

## Requirements

### Requirement: Single-repo configuration by default
`orch init` without `--workspace` SHALL write an `orch.toml` in the working directory that configures the current repo as the whole workspace: one repo entry, which is also the system repo.

#### Scenario: Init in a plain repo
- **WHEN** a user runs `orch init` in a git repo directory named `widget`
- **THEN** `orch.toml` defines exactly one repo, keyed `widget` with `path = "widget"`
- **AND** `[workspace] system_repo` is `widget`

### Requirement: Generated single-repo configuration is complete
The single-repo `orch.toml` SHALL load without errors, in single-repo mode. It SHALL define the repo-level roles the dispatcher routes tickets to, every role it defines SHALL have `level = "repo"`, and every prompt it references SHALL be a bundled prompt. It SHALL define no role named `system-plan`, `system-arch`, `system-security-arch`, `system-spec-archive`, `answer-system` or `delegate`.

#### Scenario: Config loads and routes
- **WHEN** the generated `orch.toml` is loaded
- **THEN** loading succeeds and the workspace is in single-repo mode
- **AND** the roles `plan`, `replan`, `arch`, `security-arch`, `review`, `security-review`, `answer-opus` and `spec-archive` are present with `level = "repo"`
- **AND** no role has `level = "system"`
- **AND** each role's `prompt` names a bundled prompt

#### Scenario: No system-role overrides
- **WHEN** a user runs `orch init` in a repo
- **THEN** the written `orch.toml` defines none of the roles `system-plan`, `system-arch`, `system-security-arch`, `system-spec-archive`, `answer-system` or `delegate`

### Requirement: Base branch detection
`orch init` SHALL set `base_branch` to the first local branch that exists, checking in this order: `develop`, `main`, `master`. If none of them exists, it SHALL use the currently checked-out branch. Detection SHALL use only local git state and SHALL NOT contact a remote.

#### Scenario: Git-flow repo
- **WHEN** the repo has the local branches `main` and `develop`
- **THEN** `base_branch` is `develop`

#### Scenario: Trunk repo
- **WHEN** the repo has only the local branch `main`
- **THEN** `base_branch` is `main`

#### Scenario: Other branch name
- **WHEN** the repo has only the local branch `trunk`, which is checked out
- **THEN** `base_branch` is `trunk`

#### Scenario: Not a git repo
- **WHEN** `orch init` runs in a directory that is not a git repo, or in a repo with no commits
- **THEN** `base_branch` is `main`
- **AND** the output warns that the base branch could not be detected

### Requirement: Gate detection
`orch init` SHALL set `test_command` from marker files in the working directory, using the first rule that matches:
1. `pyproject.toml` mentioning ruff → `ruff check . && ruff format --check . && pytest`
2. `.pre-commit-config.yaml` → `pre-commit run --all-files`
3. `package.json` with a real `scripts.test` → `npm test`
4. `go.mod` → `go test ./...`
5. `Cargo.toml` → `cargo test`
6. `pom.xml` → `mvn -B test`
7. `build.gradle(.kts)` → `./gradlew test` with `gradlew`, else `gradle test`
8. `pyproject.toml` → `pytest`

#### Scenario: Python with ruff
- **WHEN** `pyproject.toml` contains a `[tool.ruff]` section
- **THEN** `test_command` is `ruff check . && ruff format --check . && pytest`

#### Scenario: Pre-commit wins over package.json
- **WHEN** the directory contains `.pre-commit-config.yaml` and `package.json`, and no `pyproject.toml`
- **THEN** `test_command` is `pre-commit run --all-files`

#### Scenario: Node project
- **WHEN** the only marker file is `package.json` with `"scripts": {"test": "vitest run"}`
- **THEN** `test_command` is `npm test`

#### Scenario: Go project
- **WHEN** the only marker file is `go.mod`
- **THEN** `test_command` is `go test ./...`

#### Scenario: package.json without a test script
- **WHEN** the only marker file is `package.json` whose `scripts.test` is missing, is npm's `echo "Error: no test specified" && exit 1`, or the file is not valid JSON
- **THEN** `test_command = ""` is written and the output tells the user to set `test_command`

#### Scenario: Rust project
- **WHEN** the only marker file is `Cargo.toml`
- **THEN** `test_command` is `cargo test`

#### Scenario: Maven project
- **WHEN** the only marker file is `pom.xml`
- **THEN** `test_command` is `mvn -B test`

#### Scenario: Gradle project with wrapper
- **WHEN** the directory contains `build.gradle.kts` and `gradlew`
- **THEN** `test_command` is `./gradlew test`

#### Scenario: Gradle project without wrapper
- **WHEN** the only marker file is `build.gradle`
- **THEN** `test_command` is `gradle test`

#### Scenario: Marker content is not copied
- **WHEN** `package.json` has `"scripts": {"test": "jest; touch pwned"}`
- **THEN** `test_command` is exactly `npm test`, and no text of the file appears in `orch.toml`

### Requirement: No gate when nothing is detected
If no marker file matches, `orch init` SHALL write an empty `test_command` with a comment asking the user to set it, and SHALL say so in its console output.

#### Scenario: Unknown project type
- **WHEN** `orch init` runs in a repo that has none of the marker files
- **THEN** `test_command = ""` is written
- **AND** the output tells the user to set `test_command`

### Requirement: Detected values are written as data
Detected values (the directory name and the branch name) SHALL be written as properly escaped TOML strings. They SHALL never be written as TOML syntax or executed.

#### Scenario: Unusual directory name
- **WHEN** the repo directory name contains a quote or a backslash
- **THEN** the generated `orch.toml` still parses
- **AND** the repo's `path` equals the directory name exactly

### Requirement: Multi-repo template on request
`orch init --workspace` SHALL write the multi-repo template. The template SHALL contain one system repo and at least two project repos, all with neutral placeholder names and notes. It SHALL perform no detection.

#### Scenario: Workspace template
- **WHEN** a user runs `orch init --workspace`
- **THEN** `orch.toml` defines a system repo and project repos with placeholder names
- **AND** the file loads without errors

### Requirement: Overwrite protection and gitignore
`orch init` SHALL refuse to overwrite an existing `orch.toml` unless `--force` is given. In both modes it SHALL add `.orchestra/` to `.gitignore` if that line is not already there.

#### Scenario: Existing config
- **WHEN** `orch.toml` exists and `orch init` runs without `--force`
- **THEN** the command exits with an error and leaves the file unchanged

#### Scenario: Gitignore entry
- **WHEN** `orch init` runs in a directory whose `.gitignore` lacks `.orchestra/`
- **THEN** `.orchestra/` is appended once, and existing lines are kept

### Requirement: Init names the JUnit report
When `orch init` detects a gate, it SHALL print one hint that the gate can write JUnit XML into `$ORCH_GATE_REPORT` for `orch metrics --tests` and test budgets, naming the docs section "Gates in other languages". The written single-repo `orch.toml` SHALL contain a comment with the same pointer. Without a detected gate, the output SHALL keep the hint to set `test_command`. (REQ-379)

#### Scenario: Hint after detection
- **WHEN** `orch init` runs in a directory whose only marker file is `go.mod`
- **THEN** the output contains a hint naming `ORCH_GATE_REPORT` and "Gates in other languages"

#### Scenario: Pointer in the written file
- **WHEN** `orch init` writes `orch.toml`
- **THEN** the file loads, and a comment names `ORCH_GATE_REPORT` and "Gates in other languages"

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
