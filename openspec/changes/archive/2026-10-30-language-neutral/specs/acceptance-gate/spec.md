## MODIFIED Requirements

### Requirement: Planners write TEST lines as test selections
The bundled planner and replanner prompts SHALL tell the planner that a `TEST:` line selects tests to run after the repo's gate setup, in the repo's test runner as its `test_command` shows, that it MUST NOT contain commands copied from project documents such as `AGENTS.md` or the README, and that a ticket which only changes documents needs no `TEST:` line. The repo overview in agent prompts SHALL show `gate_setup` and `test_command` separately.

#### Scenario: Repo overview
- **WHEN** a repo sets `gate_setup = ". .venv/bin/activate"` and `test_command = "pytest"`
- **THEN** the repo overview in a rendered planner prompt shows both values, labeled as setup and gate

#### Scenario: Planner instruction
- **WHEN** the bundled planner prompt is rendered
- **THEN** its ticket format describes `TEST:` as a test selection in the repo's test runner and says documents-only tickets need none

## ADDED Requirements

### Requirement: The docs explain gates in other languages
`docs/extending.md` SHALL have a section "Gates in other languages" that names the JUnit options of pytest, gotestsum, Vitest, jest-junit, cargo-nextest, Maven Surefire and Gradle, each written to run also where `ORCH_GATE_REPORT` is unset; says what needs the report; says failing-test ids come from pytest summary lines only; and shows affected-test selection from `ORCH_GATE_CHANGED` for Go, Vitest and Jest. (REQ-381)

#### Scenario: Runners named
- **WHEN** the section "Gates in other languages" is read
- **THEN** it names `gotestsum`, `vitest`, `jest-junit`, `cargo nextest`, `surefire` and `gradle`, and every recipe that names `ORCH_GATE_REPORT` uses it only when it is set

#### Scenario: Guarded recipe without the variable
- **WHEN** the section's pytest recipe runs through `bash -c` without `ORCH_GATE_REPORT` in a directory with one passing test
- **THEN** it passes and writes no XML file

#### Scenario: Linked from the README
- **WHEN** the README section "Gates" is read
- **THEN** it links to "Gates in other languages"
