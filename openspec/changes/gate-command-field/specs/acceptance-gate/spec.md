## MODIFIED Requirements

### Requirement: Attempt gate command
After a work run, orch SHALL run the ticket's gate command (its `test` field, else its `TEST:` line) when it has one. Otherwise it SHALL run the command chosen by gate rules of stage `attempt` when they apply, else the repo's `attempt_test_command` when that is set and not empty, else its `test_command`. When all are missing or empty, there SHALL be no gate and the run counts as passed. A role with `run_tests = false` SHALL skip this gate.

#### Scenario: TEST line present
- **WHEN** a ticket's description contains `TEST: pytest tests/test_a.py`, the repo's `attempt_test_command` is `pytest -m "not e2e"` and its `test_command` is `pytest`
- **THEN** the attempt gate runs `pytest tests/test_a.py`

#### Scenario: No TEST line, attempt_test_command set
- **WHEN** a ticket has no `TEST:` line, the repo's `attempt_test_command` is `pytest -m "not e2e"` and its `test_command` is `pytest`
- **THEN** the attempt gate runs `pytest -m "not e2e"`

#### Scenario: No TEST line
- **WHEN** a ticket has no `TEST:` line, the repo has no `attempt_test_command` and its `test_command` is `pytest`
- **THEN** the attempt gate runs `pytest`

#### Scenario: attempt_test_command not a string
- **WHEN** a repo sets `attempt_test_command = ["pytest"]`
- **THEN** every `orch` command that loads the config exits non-zero naming `attempt_test_command`

#### Scenario: Gate rule at the attempt gate
- **WHEN** a ticket without a `TEST:` line changed only `docs/a.md`, the repo's `attempt_test_command` is `pytest -m unit`, and a rule `docs` with `paths = ["docs/**"]`, `command = "make docs"` and the default stages exists
- **THEN** the attempt gate runs `make docs`

#### Scenario: TEST line wins over a gate rule
- **WHEN** the same ticket's description contains `TEST: pytest tests/test_a.py`
- **THEN** the attempt gate runs `pytest tests/test_a.py`

#### Scenario: Field wins over the TEST line
- **WHEN** a ticket has `metadata.test` = `pytest tests/unit/test_b.py` and its description contains `TEST: pytest tests/test_a.py`
- **THEN** the attempt gate runs `pytest tests/unit/test_b.py`

### Requirement: Planners write TEST lines as test selections
The bundled planner and replanner prompts SHALL tell the planner to hand each ticket's test selection in the result field `test_commands`, never as a description line starting with `TEST:`; that it runs after the repo's gate setup, in the repo's test runner as `test_command` shows; that it MUST NOT contain commands copied from project documents such as `AGENTS.md` or the README; and that documents-only tickets need none. The repo overview SHALL show `gate_setup` and `test_command` separately.

#### Scenario: Repo overview
- **WHEN** a repo sets `gate_setup = ". .venv/bin/activate"` and `test_command = "pytest"`
- **THEN** the repo overview in a rendered planner prompt shows both values, labeled as setup and gate

#### Scenario: Planner instruction
- **WHEN** the bundled planner prompt is rendered
- **THEN** it describes `test_commands` as a test selection in the repo's test runner, says documents-only tickets need none, and its ticket format has no `TEST:` line
