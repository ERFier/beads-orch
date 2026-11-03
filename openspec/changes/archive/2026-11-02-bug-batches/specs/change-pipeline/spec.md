## ADDED Requirements

### Requirement: Bugs of a change batch go with its proposal
The `propose` step SHALL pass a batch's `bugs` rows to the proposer as untrusted data, and the proposal SHALL name them in a `Bugs:` line. The `plan` step SHALL move each of them that is open, unheld, role-labelled, parentless, in no plan record and not started below the change ticket when the repo has `integration_branches`; any other SHALL keep the direct path with a log line (REQ-507).

#### Scenario: Bug planned into the change
- **WHEN** the batch `doctor` has `bugs` `["x-7"]`, the repo has integration branches, and `plan` runs for its merged proposal
- **THEN** `x-7` is a child of the change ticket `Change doctor` and builds on `feature/doctor`

#### Scenario: Bug started meanwhile
- **WHEN** `x-7` started before `plan` runs
- **THEN** `x-7` keeps its parent and branch, and the log names it

#### Scenario: Proposer input
- **WHEN** the proposer prompt for the batch `doctor` is rendered
- **THEN** its batch JSON holds the bug row of `x-7` under the untrusted-data heading
