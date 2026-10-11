# acceptance-gate Specification

## Purpose
Defines how orch composes and runs the acceptance gate for a ticket: the command per attempt and at merge, the repo's setup part, the shell it runs in, and what a ticket's `TEST:` line means.

## Requirements

### Requirement: Attempt gate command
After a work run, orch SHALL run the ticket's `TEST:` line as the gate command when the description has one, otherwise the repo's `test_command`. When both are missing or empty, there SHALL be no gate and the run counts as passed, as before. A role with `run_tests = false` SHALL skip this gate.

#### Scenario: TEST line present
- **WHEN** a ticket's description contains `TEST: pytest tests/test_a.py` and the repo's `test_command` is `pytest`
- **THEN** the attempt gate runs `pytest tests/test_a.py`

#### Scenario: No TEST line
- **WHEN** a ticket has no `TEST:` line and the repo's `test_command` is `pytest`
- **THEN** the attempt gate runs `pytest`

### Requirement: Gate setup runs before every gate command
When a repo sets `gate_setup`, orch SHALL run it before each gate command for that repo (attempt and merge), in the same shell process, so that environment changes it makes (for example an activated venv or an exported variable) apply to the gate command. The gate command SHALL NOT run when the setup fails. Without `gate_setup`, or with an empty value, the gate command SHALL run exactly as before.

#### Scenario: Activation applies to a TEST line
- **WHEN** `gate_setup` is `export GATE_MARK=1` and the ticket's `TEST:` line is `test "$GATE_MARK" = 1`
- **THEN** the gate passes

#### Scenario: Setup applies to test_command
- **WHEN** `gate_setup` is `export GATE_MARK=1`, the ticket has no `TEST:` line and `test_command` is `test "$GATE_MARK" = 1`
- **THEN** the gate passes

#### Scenario: No gate_setup
- **WHEN** a repo has no `gate_setup`
- **THEN** the shell receives exactly the `TEST:` line or `test_command` as its command, as before this change

#### Scenario: Setup fails
- **WHEN** `gate_setup` exits non-zero
- **THEN** the gate command is not run and the gate fails

### Requirement: Merge gate runs the repo's full gate
Before merging a ticket into the base branch, orch SHALL run `gate_setup` followed by the repo's `test_command`, regardless of the ticket's `TEST:` line. When the repo's `test_command` is empty, orch SHALL use the ticket's `TEST:` line as before, and when both are empty there SHALL be no merge gate.

#### Scenario: Narrowed TEST line
- **WHEN** a ticket's `TEST:` line is `pytest tests/test_a.py`, the repo's `test_command` is `pytest`, and the ticket is merged
- **THEN** the merge gate runs `pytest`

#### Scenario: Repo without test_command
- **WHEN** the repo's `test_command` is empty and the ticket's `TEST:` line is `make check`
- **THEN** the merge gate runs `make check`

#### Scenario: Merge gate fails on a test outside the selection
- **WHEN** the ticket's own tests pass but another test of the full suite fails after merging the base branch
- **THEN** the merge does not happen and the ticket is sent back as a gate failure

### Requirement: Configurable gate shell
orch SHALL run every gate command, including its setup, through the argument list `[general] gate_shell` with the composed command appended as the last argument. The default SHALL be `["bash", "-lc"]`. orch SHALL NOT pass the gate command through `shell=True` or any other shell than the configured one. A `gate_shell` that is not a non-empty list of strings SHALL be rejected at config load with a message naming the key.

#### Scenario: Default shell
- **WHEN** `gate_shell` is not set
- **THEN** the gate runs as `bash -lc <command>`

#### Scenario: Shell by path
- **WHEN** `gate_shell = ["/opt/tools/bash", "-lc"]`
- **THEN** the gate runs as `/opt/tools/bash -lc <command>`

#### Scenario: Invalid value
- **WHEN** `gate_shell = "bash -lc"` (a string, not a list)
- **THEN** every `orch` command that loads the config exits non-zero naming `gate_shell`

### Requirement: Gate runs in the ticket's worktree
The gate shell SHALL start with the ticket's worktree as its working directory, both for the attempt gate and for the merge gate.

#### Scenario: Relative paths in the gate
- **WHEN** the gate command is `test -f src/new_module.py` and the ticket created that file
- **THEN** the gate passes

### Requirement: Planners write TEST lines as test selections
The bundled planner and replanner prompts SHALL tell the planner that a `TEST:` line selects tests to run after the repo's gate setup, that it MUST NOT contain commands copied from project documents such as `AGENTS.md` or the README, and that a ticket which only changes documents needs no `TEST:` line. The repo overview in agent prompts SHALL show `gate_setup` and `test_command` separately.

#### Scenario: Repo overview
- **WHEN** a repo sets `gate_setup = ". .venv/bin/activate"` and `test_command = "pytest"`
- **THEN** the repo overview in a rendered planner prompt shows both values, labeled as setup and gate

#### Scenario: Planner instruction
- **WHEN** the bundled planner prompt is rendered
- **THEN** its ticket format describes `TEST:` as a test selection and says documents-only tickets need none
