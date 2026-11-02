## MODIFIED Requirements

### Requirement: Ranking results are validated
orch SHALL accept only the known result fields, only candidate ids that exist and are open, and only the four housekeeping types; it SHALL drop everything else with a log line. A result without any valid batch, bug batch or triage verdict SHALL count as a failed run and keep the previous ranking.

#### Scenario: Unknown candidate id
- **WHEN** a batch names a ticket id that does not exist
- **THEN** that id is dropped from the batch and the drop is logged

#### Scenario: Invalid result
- **WHEN** the result has no valid batch
- **THEN** the previous ranking stays and the run counts as failed

#### Scenario: Only bug batches
- **WHEN** the input has no candidate and the result has no batch but one valid bug batch
- **THEN** orch stores the ranking and the run counts as done
