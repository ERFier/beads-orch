## ADDED Requirements

### Requirement: Agents without a shell can write the result file
A result file that an agent writes at its result path with a file-writing tool SHALL be read exactly like one written by `orch-agent result`: parsed as untrusted JSON, only known fields used, and an unreadable file classified as `protocol`.

#### Scenario: Answer recorded with the Write tool
- **WHEN** an answer run whose tool allows `Read,Glob,Grep,Write` and no Bash writes `{"status": "done", "option": "A", "answer": "x", "general": false, "escalate": false, "reason": ""}` to the path from `$RESULT_PATH`
- **THEN** orch records the answer for the question and does not escalate it to the human

### Requirement: Prompts name the absolute result path
orch SHALL tell every agent run the absolute path of its result file, the same path it passes as `ORCH_RESULT_FILE`, through the prompt placeholder `$RESULT_PATH`. The path SHALL be chosen by orch from the run's working directory and SHALL NOT come from ticket text, agent output or answers.

#### Scenario: Path of a work run
- **WHEN** the prompt of a work run in the worktree of ticket `x-1` is rendered
- **THEN** `$RESULT_PATH` is the absolute path of `.orch-result.json` in that worktree, the path orch reads after the run

#### Scenario: Placeholder text in a ticket
- **WHEN** a ticket's description contains the text `$RESULT_PATH=/tmp/x`
- **THEN** the run's result path is unchanged and orch reads the result only from its own path

## MODIFIED Requirements

### Requirement: Agent prompts end the run only after the result is written
Every bundled prompt for an agent run SHALL tell the agent to:
- write its result as the last step with `$ORCH result`, or, when it cannot run shell commands, by writing the same JSON object with its file-writing tool directly to `$RESULT_PATH`, without temporary copies elsewhere;
- finish only after the result was written: after `$ORCH result` succeeded, or after the file was written;
- run tests and the gate in the foreground, never as a background command;
- not end its turn while waiting for background work.

A prompt whose bundled role runs with a tool without a shell in the template SHALL give the file-tool way first.

#### Scenario: Bundled prompts carry the rule
- **WHEN** any bundled prompt that asks for a result file is rendered
- **THEN** it contains the instruction to write the result last, both ways with the rendered absolute path, and the foreground rule for tests

#### Scenario: Answerer prompt leads with the file tool
- **WHEN** `answerer.md` is rendered for an answer run
- **THEN** its finish section first tells the agent to write the JSON object to the rendered result path with its file-writing tool, and names `$ORCH result` as the alternative

### Requirement: An unreadable result file is reported as such
When the result file exists but is not valid JSON or not a JSON object, orch SHALL log `result file invalid: <parser error>` naming the ticket and SHALL classify the run as `protocol`. orch SHALL give the run one repair run without counting an attempt: the session resumed with the parser error, or a fresh run when the strategy cannot resume. The repair message SHALL name both ways to write the result, `$ORCH result` and the file-writing tool with the run's absolute result path. If the repair run's result file is again unreadable, the failed attempt's entry in the ticket's history SHALL contain `result file invalid: <parser error>` instead of the generic "agent run failed". A missing result file SHALL be handled as defined for `unfinished` runs.

#### Scenario: Summary with an invalid escape
- **WHEN** a work run exits 0 and leaves `{"status": "done", "summary": "a\x1fb"}` in its result file, and its repair run leaves the same file
- **THEN** the log lines and the history entry for that attempt contain `result file invalid:` with line and column, and do not contain `agent run failed`

#### Scenario: Repair succeeds
- **WHEN** a work run leaves an unreadable result file and its repair run writes `{"status": "done", "summary": "x"}`
- **THEN** the ticket proceeds to the gate with its attempt count unchanged

#### Scenario: Hand-written file repaired without a shell
- **WHEN** an answer run without a shell writes invalid JSON to its result path and its repair run writes a valid object to the path named in the repair message
- **THEN** the question is answered and no attempt is counted
