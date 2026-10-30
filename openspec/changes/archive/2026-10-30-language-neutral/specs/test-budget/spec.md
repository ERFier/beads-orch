## ADDED Requirements

### Requirement: Doctor warns when a budgeted repo writes no JUnit report
When a repo sets `test_budget_s` or `test_budget_e2e` and no other `test-budget` warning applies, the check SHALL warn if the repo's newest passed full merge gate in the journal without `rules` has no `tests` field, or, without such a line, if no merge gate command (`test_command`, `integration_test_command`, a `gate_rules` command of stage `integration` or `base`) contains `ORCH_GATE_REPORT`. It SHALL never fail. (REQ-382)

#### Scenario: Command without a report
- **WHEN** a repo with `integration_branches = true` sets `test_budget_s = 30` and `test_command = "go test ./..."`, and the journal has no full merge gate of the repo
- **THEN** the `test-budget` line shows `warn`, names `ORCH_GATE_REPORT`, and its hint names "Gates in other languages"

#### Scenario: Journal shows a report
- **WHEN** the repo's `test_command` is `make test` and its newest passed full merge gate line has a `tests` field
- **THEN** the `test-budget` line shows `ok`

#### Scenario: Journal shows no report
- **WHEN** the repo's `test_command` names `ORCH_GATE_REPORT` and its newest passed full merge gate line has no `tests` field
- **THEN** the `test-budget` line shows `warn` naming the newest full merge gate

#### Scenario: No budget
- **WHEN** a repo sets neither `test_budget_s` nor `test_budget_e2e`
- **THEN** the `test-budget` line shows `ok` and the journal is not read
