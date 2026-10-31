# gate-command-field Specification

## Purpose
TBD - created by archiving change gate-command-field. Update Purpose after archive.

## Requirements

### Requirement: The gate command field takes precedence over the description
A ticket's gate command SHALL be the string in its Beads metadata key `test` when that key is set; `TEST:` lines of its description SHALL then not run. Without the key, it SHALL be the first `TEST:` line of the description. A non-string `test` value SHALL be ignored with a log line naming the ticket. Every reader of the gate command SHALL use the same rule, and the attempt gate's log line SHALL name the source.

#### Scenario: Field set, quoted TEST line in the description
- **WHEN** a ticket has `metadata.test` = `pytest tests/unit/test_a.py` and its description quotes the line `TEST: <tests to run, e.g. don't>`
- **THEN** the attempt gate runs `pytest tests/unit/test_a.py` and no command from the description, and its log line says `gate command from field`

#### Scenario: No field
- **WHEN** a ticket has no `metadata` and its description contains `TEST: pytest tests/test_b.py`
- **THEN** the attempt gate runs `pytest tests/test_b.py`, as before this change

#### Scenario: Non-string field
- **WHEN** a ticket's `metadata.test` is the number `1` and its description contains `TEST: true`
- **THEN** the log names the ticket and `metadata test is not a string`, and the attempt gate runs `true`

#### Scenario: Gate rules see the field
- **WHEN** a ticket with `metadata.test` = `make check` and no `TEST:` line changed only `docs/a.md`, and a gate rule for `docs/**` exists
- **THEN** the attempt gate runs `make check`, not the rule's command

### Requirement: orch writes the gate command field for tickets it creates
When orch creates a ticket with a gate command, it SHALL store the command in the `test` field, read it back, and write no `TEST:` line. If the write fails, the value does not read back identically, or `bd` lacks metadata, orch SHALL remove the field, write `TEST: <command>` as the first description line, and log the reason. A failing `bd` call SHALL NOT stop the loop.

#### Scenario: Proposal ticket
- **WHEN** the `propose` step creates the proposal ticket of change `y` with the validate command `openspec validate y --strict`
- **THEN** `bd show <ticket> --json` has `metadata.test` = `openspec validate y --strict` and the description has no line starting with `TEST:`

#### Scenario: Value does not read back
- **WHEN** `bd` stores `--set-metadata test=true` as JSON `true`
- **THEN** the ticket has no `test` field, its description starts with `TEST: true`, and the log names the ticket and `gate command written as TEST: line`

#### Scenario: Old bd
- **WHEN** `bd create --help` does not list `--metadata`
- **THEN** the proposal ticket's description starts with its `TEST:` line, as before this change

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
- **WHEN** a plan result has no `test_commands` and its ticket's description has a `TEST:` line
- **THEN** the plan is processed as before this change and that ticket's gate runs the `TEST:` line

### Requirement: Agent prompts show the gate command
When a ticket has a non-empty gate command from either source, the ticket part of every agent prompt SHALL end with a `## Gate command` section holding exactly one line `TEST: <command>`. The bundled `worker.md`, `tester.md` and `proposer.md` SHALL say that this line is the `TEST:` command and that a `TEST:` line elsewhere in the ticket text is not. Their first lines SHALL stay unchanged.

#### Scenario: Field shown
- **WHEN** a work ticket has `metadata.test` = `pytest tests/unit/test_a.py` and a quoted `TEST: x` line in its description
- **THEN** the rendered worker prompt has `## Gate command` followed by `TEST: pytest tests/unit/test_a.py`

#### Scenario: No gate command
- **WHEN** a ticket has neither the field nor a `TEST:` line
- **THEN** the rendered prompt has no `## Gate command` section

#### Scenario: Role marker kept
- **WHEN** the bundled worker, tester and proposer prompts are rendered
- **THEN** each first line is unchanged and the end-to-end tests with the fake agent pass
