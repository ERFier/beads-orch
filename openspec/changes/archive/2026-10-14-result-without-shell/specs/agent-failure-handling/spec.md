## MODIFIED Requirements

### Requirement: A run that ended too early is continued once for free
orch SHALL classify a run as `unfinished` when it leaves no result file and either exits 0, or times out in a worktree with uncommitted changes, unless the run asked a question that is still open. orch SHALL continue it once without counting an attempt: by resuming its session with a fixed message when the strategy supports resume, otherwise by a fresh run. The fixed message SHALL name both ways to write the result, `$ORCH result` and writing the JSON object with a file-writing tool to the run's absolute result path, so that a run whose result command was refused can finish. orch SHALL NOT read the agent's output to decide whether a command was refused. If the continuation is again `unfinished`, it SHALL count as a failed attempt.

#### Scenario: Agent ended waiting for background tests
- **WHEN** a `claude-code` work run exits 0 with the last line "I'll wait for the background task's completion notification" and no result file, and the resumed session then writes a done result
- **THEN** the ticket proceeds to the gate with its attempt count unchanged

#### Scenario: Result command refused, continuation writes the file
- **WHEN** an answer run exits 0 without a result file because its tool may not run `orch-agent result`, and the resumed session writes the answer to the result path given in the continuation message
- **THEN** the question is answered and no attempt is counted

#### Scenario: Twice unfinished
- **WHEN** both the run and its continuation end without a result file
- **THEN** one failed attempt is counted with the reason "no result file"

#### Scenario: Run that asked a question
- **WHEN** a run exits 0 without a result file after asking a question with `$ORCH ask`
- **THEN** orch does not continue it and the ticket waits for the answer, as before

#### Scenario: Timeout without changes
- **WHEN** a run times out and its worktree has no uncommitted changes
- **THEN** the run counts as a failed attempt as before
