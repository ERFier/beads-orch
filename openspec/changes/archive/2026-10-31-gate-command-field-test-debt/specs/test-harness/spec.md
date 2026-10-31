## ADDED Requirements

### Requirement: Gate command field restores are shown in process
The restore of the run's ticket's `test` field SHALL be tested in process against `agents.restore_ticket`: setting it back, unsetting it, a failing write, and log lines without field values. `tests/e2e` SHALL keep one flow in which an agent changes the run's ticket's gate command and the attempt gate runs the restored one. Every scenario of "orch restores the run's ticket after an agent run" SHALL keep a test.

#### Scenario: Rewritten gate command in one flow
- **WHEN** the e2e flow runs a ticket whose `test` field passes the gate and whose agent sets the field to a command that fails it
- **THEN** after the run the field holds its old value, the attempt gate passes, the output names `test field changed` and neither value appears in the output or the ticket history

#### Scenario: Restore cases in process
- **WHEN** the unit test calls `agents.restore_ticket` for a field that was set and changed, set and removed, absent and added, and set with a failing write
- **THEN** it records `set_metadata` with the old value, `set_metadata` with the old value, `unset_metadata`, and the log line `t1: restoring test field failed: 1`, and no log line or returned line holds the old value

### Requirement: Gate command field writes keep one e2e flow
The proposal ticket's field and its `TEST:` line fallback SHALL be tested in process against `pipeline._propose`. The existing e2e proposal flow SHALL show the field on the proposal ticket. Every REQ id and every `gate-command-field` scenario SHALL keep at least one test.

#### Scenario: Proposal ticket without metadata in process
- **WHEN** the unit test runs `pipeline._propose` without metadata support
- **THEN** the proposal ticket's description is the one with its `TEST:` line, as before `gate-command-field`

#### Scenario: E2e count of the gate command field
- **WHEN** `tests/e2e` is collected after this change
- **THEN** it holds one of the seven e2e tests that `gate-command-field` added, and `pytest --req-report` lists every REQ id it listed before
