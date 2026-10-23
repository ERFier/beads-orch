## MODIFIED Requirements

### Requirement: Each change's test cost is measured from the journal
For a change, orch SHALL take its last passed full merge gate G and the repo's last passed full merge gate R that started before the change's first one and belongs to another ticket. It SHALL compute `gate_s`, `added_s` (G minus R), and, only when both lines have a `tests` summary, `added_tests`, `added_e2e` (the difference in the count of the `test_budget_e2e_group` group, a missing group counting 0) and `est_s`.

#### Scenario: Change adds tests
- **WHEN** R took 400 s with 4000 tests and 980 in group `tests/e2e`, and G took 460 s with 4100 tests and 1000 in that group
- **THEN** the change's budget result is `gate_s` 460, `added_s` 60, `added_tests` 100 and `added_e2e` 20

#### Scenario: No test summary
- **WHEN** R has no `tests` summary
- **THEN** `added_s` is computed and `added_tests`, `added_e2e` and `est_s` are unknown

#### Scenario: No earlier gate
- **WHEN** the repo has no passed full merge gate before the change
- **THEN** the change has no budget result and nothing is noted or filed

### Requirement: A change over budget is noted and becomes a candidate
A change SHALL exceed its budget when `est_s` is known and greater than `test_budget_s`, or `added_e2e` is known and greater than `test_budget_e2e`; an unset key never counts, and `added_s` never counts. orch SHALL then append a `Test budget exceeded` line to the epic's notes and append the data to an open `test-debt` ticket of the repo, or without one create one candidate with labels `openspec-candidate` and `test-debt` and no `role:` label.

#### Scenario: Gate time over budget
- **WHEN** `test_budget_s = 30` and a change merge measures `est_s` 60
- **THEN** the epic's notes say the budget was exceeded, and one ticket `Pay test debt of change <name>` with labels `openspec-candidate` and `test-debt` exists

#### Scenario: Within budget
- **WHEN** `test_budget_s = 120`, `test_budget_e2e = 30` and the change measures `est_s` 60 and `added_e2e` 20
- **THEN** no note is appended and no ticket is created

#### Scenario: One open candidate
- **WHEN** a `test-debt` ticket is open and another change exceeds its budget
- **THEN** no second ticket is created and the open ticket's notes gain that change's data

#### Scenario: Never dispatched
- **WHEN** the `test-debt` candidate exists
- **THEN** orch never runs an agent on it, and the next ranking run receives it as a candidate

#### Scenario: Wall time alone
- **WHEN** `test_budget_s = 30`, a change adds no tests, and its gate took 210.8 s longer than R
- **THEN** `est_s` is 0, no note is appended and no ticket is created

#### Scenario: Unknown estimate
- **WHEN** `test_budget_s = 30`, R has no `tests` summary and `added_s` is 60
- **THEN** the change does not exceed its time budget

## ADDED Requirements

### Requirement: The budget estimates the time a change's tests add
`est_s` SHALL be the sum over G's `tests.groups` of the group's count in G minus its count in R (0 when missing), times G's seconds per test of that group, scaled by G's `duration_s` over the sum of G's group seconds and rounded to 0.1. A group only in R SHALL use R's seconds per test. Without group seconds `est_s` SHALL be unknown.

#### Scenario: Estimate from group means
- **WHEN** G took 500 s with `tests/e2e` 1000 tests in 4000 s and `tests/unit` 2000 tests in 1000 s, and R had 980 and 1960 tests in those groups
- **THEN** `est_s` is 10.0

#### Scenario: Removed tests
- **WHEN** G has 10 fewer `tests/e2e` tests than R and the same count in every other group
- **THEN** `est_s` is negative

### Requirement: The budget reports the journal's gate noise
orch SHALL compute `noise_s` as 2 × 1.4826 × the median absolute deviation of the `duration_s` of the last 10 passed full merge gates of the repo that belong to other tickets and started before the change's first one, rounded to 0.1, and unknown with fewer than 3 such gates. `noise_s` SHALL be stored with the result, shown next to `added_s` in the epic note and the candidate data, and never decide whether a change exceeds its budget.

#### Scenario: Ten earlier gates
- **WHEN** the ten earlier gates took 400, 420, 440, 460, 480, 500, 520, 540, 560 and 580 s
- **THEN** `noise_s` is 148.3

#### Scenario: Too few gates
- **WHEN** only two earlier gates exist
- **THEN** `noise_s` is unknown and the rest of the result is computed

### Requirement: The budget never notes on a candidate the change closes
When orch chooses the open `test-debt` ticket for a change's data, it SHALL skip every ticket the change's `close-candidates` step closes (the change's candidate ids). Without another open `test-debt` ticket it SHALL create a new candidate.

#### Scenario: The change pays the only open debt
- **WHEN** the only open `test-debt` ticket is one of the merging change's candidates and the change exceeds its budget
- **THEN** a new `test-debt` candidate holds the change's data, and the candidate the change closes gains no note

### Requirement: orch measures a test-debt change
At the change merge of a change whose candidates include an open `test-debt` ticket, orch SHALL append one `Test debt measured` note to the epic, within budget too: R's and G's ticket, wall seconds and test count, `added_s`, `noise_s`, `est_s`, and R's and G's `tests.groups` inside an escaped JSON block. No such change SHALL need an agent to run the full gate.

#### Scenario: Before and after on the epic
- **WHEN** a change whose candidates include an open `test-debt` ticket is merged within budget
- **THEN** the epic's notes hold one `Test debt measured` note with R's and G's wall seconds and test counts

#### Scenario: Ordinary change
- **WHEN** a change without a `test-debt` candidate is merged within budget
- **THEN** no note is appended

### Requirement: The test-debt candidate asks for no gate runs
The description of a new `test-debt` candidate SHALL NOT ask for running the full merge gate, and SHALL say that orch measures the change at its change merge and notes the result on the change's epic.

#### Scenario: Candidate text
- **WHEN** orch creates a `test-debt` candidate
- **THEN** its description contains no gate command and says orch measures the change at its change merge
