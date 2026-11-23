# gate-command-field Specification

## Purpose
TBD - created by archiving change gate-command-field. Update Purpose after archive.

## Requirements

### Requirement: The gate command field takes precedence over the description
A ticket's gate command SHALL be the string in its Beads metadata key `test` only. A description line starting with `TEST:` SHALL be ordinary text: it SHALL NOT be run and SHALL NOT make the ticket have a gate command. A non-string `test` value SHALL be ignored with a log line naming the ticket, and the ticket then has no gate command. Every reader of the gate command SHALL use the same rule, and the attempt gate's log line SHALL name the source.

#### Scenario: Field set, quoted TEST line in the description
- **WHEN** a ticket has `metadata.test` = `pytest tests/unit/test_a.py` and its description quotes the line `TEST: <tests to run, e.g. don't>`
- **THEN** the attempt gate runs `pytest tests/unit/test_a.py` and no command from the description, and its log line says `gate command from field`

#### Scenario: Description prefix line without the key
- **WHEN** a ticket has no `metadata`, no gate rule of stage `attempt` applies, the repo has no `attempt_test_command` and its `test_command` is `pytest`, and its description contains `TEST: pytest tests/test_b.py`
- **THEN** the description line is not run: the attempt gate runs `pytest`, the command the acceptance gate selects for a ticket without a gate command

#### Scenario: Non-string field
- **WHEN** a ticket's `metadata.test` is the number `1`, its description contains `TEST: true`, no gate rule of stage `attempt` applies, the repo has no `attempt_test_command` and its `test_command` is `pytest`
- **THEN** the log names the ticket and `metadata test is not a string`, the ticket has no gate command, and the attempt gate runs `pytest`, not `true`

#### Scenario: Gate rules see the field
- **WHEN** a ticket with `metadata.test` = `make check` and no other gate command changed only `docs/a.md`, and a gate rule for `docs/**` exists
- **THEN** the attempt gate runs `make check`, not the rule's command

### Requirement: orch writes the gate command field for tickets it creates
When orch creates a ticket with a gate command, it SHALL store the command in the `test` field, read it back, and write no description line. If the write fails, the value does not read back identically, or `bd` lacks metadata, orch SHALL remove its own write, leave the description unchanged, add `needs-human` to the ticket with a note naming the reason (`no metadata`, `write failed` or `value did not read back`), and log `<ticket>: gate command not stored (<reason>); held`. Nothing SHALL fall back to a description line. A failing `bd` call SHALL NOT stop the loop.

#### Scenario: Proposal ticket
- **WHEN** the `propose` step creates the proposal ticket of change `y` with the validate command `openspec validate y --strict`
- **THEN** `bd show <ticket> --json` has `metadata.test` = `openspec validate y --strict`, the description holds orch's text with no gate line, and the ticket's gate command is the key alone

#### Scenario: Value does not read back
- **WHEN** `bd` stores `--set-metadata test=true` as JSON `true`
- **THEN** the ticket has no `test` field, its description is unchanged, it has the label `needs-human` and a note naming `value did not read back`, and the log names the ticket and `gate command not stored (value did not read back); held`

#### Scenario: Write fails
- **WHEN** `bd` fails to store `metadata.test` for a ticket orch creates
- **THEN** the ticket has no `test` field, its description is unchanged, it has the label `needs-human` and a note naming `write failed`, and the log names the ticket and `gate command not stored (write failed); held`

#### Scenario: Old bd
- **WHEN** `bd create --help` does not list `--metadata`
- **THEN** the proposal ticket is held with `needs-human` and the note `no metadata`, its description is unchanged, and `orch doctor` reports the missing flag as a failure

### Requirement: Planners hand gate commands in the result field test_commands
The `plan` and `replan` results MAY carry `test_commands`, an object from ticket id to command. orch SHALL write an entry to that ticket's `test` field, as for tickets it creates, only when the id is a ticket the run created and orch accepted, and the value is a string of 1 to 2000 characters after stripping without line breaks or control characters. Other entries SHALL be skipped with a log line without values; the plan SHALL NOT fail.

#### Scenario: Valid entry
- **WHEN** a plan run creates ticket `e.1` and its result has `"test_commands": {"e.1": "pytest tests/unit/test_x.py"}`
- **THEN** after the result is processed `e.1` has `metadata.test` = `pytest tests/unit/test_x.py`

#### Scenario: Foreign id
- **WHEN** the result has an entry for `other-7`, which the run did not create
- **THEN** `other-7` is unchanged and the log says `test_commands entry other-7 ignored`

#### Scenario: Line break in the value
- **WHEN** the entry for `e.1` is `pytest\nrm -rf ~`
- **THEN** `e.1` gets no `test` field, the log names the entry without its value, and the plan's other tickets are processed

#### Scenario: Result without the field
- **WHEN** a plan result has no `test_commands`, its ticket's description has a `TEST:` line, no gate rule of stage `attempt` applies, and the repo has no `attempt_test_command` and its `test_command` is `pytest`
- **THEN** the plan is processed as before this change, that ticket has no gate command, and its attempt gate runs `pytest`, not the description line

### Requirement: Agent prompts show the gate command
When a ticket has a non-empty gate command, the ticket part of every agent prompt SHALL end with a `## Gate command` section holding exactly one line with the command, without a `TEST:` prefix. The bundled `worker.md`, `tester.md` and `proposer.md` SHALL say that the line under `## Gate command` is the gate command and that only that line is. Their first lines SHALL stay unchanged.

#### Scenario: Field shown
- **WHEN** a work ticket has `metadata.test` = `pytest tests/unit/test_a.py` and a quoted `TEST: x` line in its description
- **THEN** the rendered worker prompt has `## Gate command` followed by `pytest tests/unit/test_a.py`, and no line `TEST: x` in that section

#### Scenario: No gate command
- **WHEN** a ticket has no `test` field, even if its description has a `TEST:` line
- **THEN** the rendered prompt has no `## Gate command` section

#### Scenario: Role marker kept
- **WHEN** the bundled worker, tester and proposer prompts are rendered
- **THEN** each first line is unchanged and the end-to-end tests with the fake agent pass
