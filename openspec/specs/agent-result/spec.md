# agent-result Specification

## Purpose
Defines how an agent hands its single structured output, the result file, to orch: a command that only writes valid results, how orch reports a result file it cannot read, and the rule that a headless run ends only after its result is written.

## Requirements

### Requirement: orch-agent result writes a valid result file
`orch-agent result` SHALL accept the result as a JSON object on stdin, or as `--status` with an optional `--summary`. It SHALL write the result file to the path orch passes to the run as `ORCH_RESULT_FILE`, from any working directory, replacing the file atomically, and print a confirmation. Without `ORCH_RESULT_FILE` it SHALL write the result file in the run's working directory as before. The fields SHALL be written unchanged. `orch-agent result` SHALL NOT add, drop or interpret role-specific fields.

#### Scenario: Result from options
- **WHEN** an agent runs `orch-agent result --status done --summary "Added the parser and two tests"`
- **THEN** the result file contains `{"status": "done", "summary": "Added the parser and two tests"}`, and orch reads it as a done result

#### Scenario: Result with role fields on stdin
- **WHEN** a reviewer pipes `{"status": "approved", "findings": [], "notes": "ok"}` into `orch-agent result`
- **THEN** the result file contains exactly these three fields

#### Scenario: Plan agent inside a repo copy
- **WHEN** a plan agent, started in the snapshot root, runs `cd beads-orch && orch-agent result --status done`
- **THEN** the result file is written to the snapshot root, where orch reads it, and the plan run is processed as done

#### Scenario: Invalid result path
- **WHEN** `ORCH_RESULT_FILE` is a relative path, or its file name is not `.orch-result.json`, or its directory does not exist
- **THEN** `orch-agent result` exits non-zero naming the variable and writes nothing

### Requirement: orch-agent result rejects invalid input
`orch-agent result` SHALL exit non-zero without writing or changing the result file when its input is not valid JSON, is not a JSON object, or lacks a string `status`. Its message SHALL name the problem. For a parse error, the message SHALL include the line, column and an excerpt around the position. Control characters in option values SHALL be escaped so that the file is valid JSON.

#### Scenario: Invalid escape
- **WHEN** an agent pipes `{"status": "done", "summary": "a\x00b"}` into `orch-agent result`
- **THEN** the command exits non-zero, reports the invalid escape with line 1 and its column, and no result file exists

#### Scenario: Missing status
- **WHEN** an agent pipes `{"summary": "done"}` into `orch-agent result`
- **THEN** the command exits non-zero and says `status` is required

#### Scenario: Control character in an option
- **WHEN** an agent runs `orch-agent result --status done --summary` with a summary that contains a tab and the control character U+001F
- **THEN** the result file parses as JSON and orch reads the summary with both characters

### Requirement: Hand-written result files stay accepted
orch SHALL keep reading a result file the agent wrote directly. The result file's name, location and fields SHALL stay unchanged.

#### Scenario: Custom prompt writes the file itself
- **WHEN** an agent writes `.orch-result.json` with `{"status": "done", "summary": "x"}` without using `orch-agent`
- **THEN** orch processes the run as done

### Requirement: An unreadable result file is reported as such
When the result file exists but is not valid JSON or not a JSON object, orch SHALL log `result file invalid: <parser error>` naming the ticket and SHALL classify the run as `protocol`. orch SHALL give the run one repair run without counting an attempt: the session resumed with the parser error, or a fresh run when the strategy cannot resume. If the repair run's result file is again unreadable, the failed attempt's entry in the ticket's history SHALL contain `result file invalid: <parser error>` instead of the generic "agent run failed". A missing result file SHALL be handled as defined for `unfinished` runs.

#### Scenario: Summary with an invalid escape
- **WHEN** a work run exits 0 and leaves `{"status": "done", "summary": "a\x1fb"}` in its result file, and its repair run leaves the same file
- **THEN** the log lines and the history entry for that attempt contain `result file invalid:` with line and column, and do not contain `agent run failed`

#### Scenario: Repair succeeds
- **WHEN** a work run leaves an unreadable result file and its repair run writes `{"status": "done", "summary": "x"}`
- **THEN** the ticket proceeds to the gate with its attempt count unchanged

### Requirement: Agent prompts end the run only after the result is written
Every bundled prompt for an agent run SHALL tell the agent to:
- write its result with `$ORCH result` as the last step, and finish only after that command succeeded;
- run tests and the gate in the foreground, never as a background command;
- not end its turn while waiting for background work.

#### Scenario: Bundled prompts carry the rule
- **WHEN** any bundled prompt that asks for a result file is rendered
- **THEN** it contains the instruction to run `$ORCH result` last and the foreground rule for tests
