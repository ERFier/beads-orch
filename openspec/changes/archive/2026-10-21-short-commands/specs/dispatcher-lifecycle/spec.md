## MODIFIED Requirements

### Requirement: Concurrent commands do not lose state changes
State changes made by `orch run`, `orch approve`, `orch pause`, `orch unpause`, `orch answer`, `orch plan` and `orch ask` SHALL be written so that a change by one command is never overwritten by another command that loaded the state earlier. Writes SHALL be atomic: a crash during a write leaves either the old or the new file.

#### Scenario: Approve during a run
- **WHEN** `orch approve` records the approval of ticket A while `orch run` is processing ticket B, and both save afterwards
- **THEN** the state file contains A's approval and B's processing result

#### Scenario: Archive ticket recorded once
- **WHEN** `orch run` records an archive ticket for a change while another command saves state
- **THEN** the record survives, and the next pass does not create a second archive ticket

#### Scenario: Pause during a run
- **WHEN** `orch pause --all` saves the dispatch hold while `orch run` saves a merge result
- **THEN** the state file contains both, and the next pass starts no ticket
