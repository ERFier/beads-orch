## MODIFIED Requirements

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

## ADDED Requirements

### Requirement: Init names the JUnit report
When `orch init` detects a gate, it SHALL print one hint that the gate can write JUnit XML into `$ORCH_GATE_REPORT` for `orch metrics --tests` and test budgets, naming the docs section "Gates in other languages". The written single-repo `orch.toml` SHALL contain a comment with the same pointer. Without a detected gate, the output SHALL keep the hint to set `test_command`. (REQ-379)

#### Scenario: Hint after detection
- **WHEN** `orch init` runs in a directory whose only marker file is `go.mod`
- **THEN** the output contains a hint naming `ORCH_GATE_REPORT` and "Gates in other languages"

#### Scenario: Pointer in the written file
- **WHEN** `orch init` writes `orch.toml`
- **THEN** the file loads, and a comment names `ORCH_GATE_REPORT` and "Gates in other languages"
