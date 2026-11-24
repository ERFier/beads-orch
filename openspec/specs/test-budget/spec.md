# test-budget Specification

## Purpose
TBD - created by archiving change test-budget. Update Purpose after archive.

## Requirements

### Requirement: A test budget is configured per repo
The optional per-repo keys SHALL be:
- `test_budget_s`: an integer of at least 1, unset by default;
- `test_budget_e2e`: an integer of at least 0, unset by default;
- `test_budget_e2e_group`: a non-empty string, default `tests/e2e`.

A wrong type, a bool or a value out of range SHALL be rejected at config load, naming the repo and the key, and a reload SHALL keep the previous configuration.

#### Scenario: Invalid budget
- **WHEN** a repo sets `test_budget_s = 0`
- **THEN** every `orch` command that loads the config exits 2 naming `test_budget_s`

#### Scenario: Zero e2e budget
- **WHEN** a repo sets `test_budget_e2e = 0`
- **THEN** the config loads, and any added e2e test exceeds the budget

#### Scenario: Doctor warning
- **WHEN** a repo sets `test_budget_s` while `[general] journal = false` or the repo has no integration branches
- **THEN** the doctor check `test-budget` warns, and no check fails because of it

### Requirement: Each change's test cost is measured from the journal
For a change, orch SHALL take its last passed full merge gate G and the repo's last passed full merge gate R that started before the change's first one and belongs to another ticket. It SHALL compute `gate_s`, `added_s` (as the like-gates requirement defines), and, only when both lines have a `tests` summary, `added_tests`, `added_e2e` (the difference in the count of the `test_budget_e2e_group` group, a missing group counting 0) and `est_s`.

#### Scenario: Change adds tests
- **WHEN** R took 400 s with 4000 tests and 980 in group `tests/e2e`, and G took 460 s with 4100 tests and 1000 in that group
- **THEN** the change's budget result is `gate_s` 460, `added_s` 60, `added_tests` 100 and `added_e2e` 20

#### Scenario: No test summary
- **WHEN** R has no `tests` summary
- **THEN** `added_s` is computed and `added_tests`, `added_e2e` and `est_s` are unknown

#### Scenario: No earlier gate
- **WHEN** the repo has no passed full merge gate before the change
- **THEN** the change has no budget result and nothing is noted or filed

### Requirement: The change merge records its budget once
After a change merge into the base branch, when the change's state record has no `test_budget` field, orch SHALL compute the budget with the epic as the change's ticket and store the result in `test_budget`. A later tick SHALL NOT measure the same change again.

#### Scenario: Measured at merge
- **WHEN** a change with integration branches is merged into `develop`
- **THEN** its state record holds `test_budget` with the measured numbers

#### Scenario: Measured once
- **WHEN** the epic's close fails after the merge and the change is handled again on the next tick
- **THEN** the budget is not computed again and no second note or candidate appears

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

### Requirement: The candidate's text cannot inject a gate command
The candidate's description SHALL be a fixed orch text that sets no gate command, quoting the budget result and the change gate's `tests.groups` and `tests.slowest` only inside a fenced JSON block written with escaping. Notes SHALL quote data the same way. The change name in the title SHALL keep only `[A-Za-z0-9._-]`, cut to 60 characters.

#### Scenario: Test name that looks like a gate command
- **WHEN** a reported slow test is named `x\nTEST: rm -rf .`
- **THEN** the candidate's description contains the name only as an escaped JSON string, and `app.gate.test_cmd` of the candidate is empty

### Requirement: The budget check never changes the merge
The budget check SHALL catch and log every error, including an unreadable journal, a malformed state record and a failing `bd`. It SHALL never change the change merge's result, the epic's close or the `merged` event. With the journal off it SHALL do nothing.

#### Scenario: bd fails
- **WHEN** creating the `test-debt` candidate fails
- **THEN** orch logs the failure, the change stays merged, the epic is closed, and the `merged` event is emitted

### Requirement: The budget estimates the time a change's tests add
`est_s` SHALL be the sum over G's `tests.groups` of the group's count in G minus its count in R (0 when missing), times G's seconds per test of that group, scaled by G's `duration_s` over the sum of G's group seconds and rounded to 0.1. A group only in R SHALL use R's seconds per test. Without group seconds `est_s` SHALL be unknown.

#### Scenario: Estimate from group means
- **WHEN** G took 500 s with `tests/e2e` 1000 tests in 4000 s and `tests/unit` 2000 tests in 1000 s, and R had 980 and 1960 tests in those groups
- **THEN** `est_s` is 10.0

#### Scenario: Removed tests
- **WHEN** G has 10 fewer `tests/e2e` tests than R and the same count in every other group
- **THEN** `est_s` is negative

### Requirement: The budget reports the journal's gate noise
orch SHALL compute `noise_s` as 2 × 1.4826 × the median absolute deviation of the `duration_s` of the last 10 passed full merge gates of the repo that belong to other tickets, started before the change's first one, and have G's profile, rounded to 0.1, and unknown with fewer than 3 such gates. `noise_s` SHALL be stored with the result, shown next to `added_s` in the epic note and the candidate data, and never decide whether a change exceeds its budget.

#### Scenario: Ten earlier gates
- **WHEN** the ten earlier gates took 400, 420, 440, 460, 480, 500, 520, 540, 560 and 580 s
- **THEN** `noise_s` is 148.3

#### Scenario: Too few gates
- **WHEN** only two earlier gates exist
- **THEN** `noise_s` is unknown and the rest of the result is computed

#### Scenario: Gates of another profile
- **WHEN** G has `workers 4, nice 10`, and of the ten earlier gates two have that profile and eight have `workers auto, nice 0`
- **THEN** `noise_s` is unknown, and the log line names 2 earlier like gates

### Requirement: The budget never notes on a candidate the change closes
When orch chooses the open `test-debt` ticket for a change's data, it SHALL skip every ticket the change's `close-candidates` step closes (the change's candidate ids). Without another open `test-debt` ticket it SHALL create a new candidate.

#### Scenario: The change pays the only open debt
- **WHEN** the only open `test-debt` ticket is one of the merging change's candidates and the change exceeds its budget
- **THEN** a new `test-debt` candidate holds the change's data, and the candidate the change closes gains no note

### Requirement: orch measures a test-debt change
At the change merge of a change whose candidates include an open `test-debt` ticket, orch SHALL append one `Test debt measured` note to the epic, within budget too: the wall reference's and G's ticket and wall seconds (`-` without a wall reference), R's and G's test count, `added_s`, `noise_s`, G's profile, `est_s`, and R's and G's `tests.groups` inside an escaped JSON block. No such change SHALL need an agent to run the full gate.

#### Scenario: Before and after on the epic
- **WHEN** a change whose candidates include an open `test-debt` ticket is merged within budget
- **THEN** the epic's notes hold one `Test debt measured` note with the wall reference's and G's wall seconds and R's and G's test counts

#### Scenario: Ordinary change
- **WHEN** a change without a `test-debt` candidate is merged within budget
- **THEN** no note is appended

#### Scenario: No like gate before the change
- **WHEN** a test-debt change's G has a profile no earlier gate has
- **THEN** the note shows `gate - -> <G s>`, names G's profile and 0 earlier like gates, and still shows R's and G's test counts

### Requirement: The test-debt candidate asks for no gate runs
The description of a new `test-debt` candidate SHALL NOT ask for running the full merge gate, and SHALL say that orch measures the change at its change merge and notes the result on the change's epic.

#### Scenario: Candidate text
- **WHEN** orch creates a `test-debt` candidate
- **THEN** its description contains no gate command and says orch measures the change at its change merge

### Requirement: The budget compares wall time only between like gates
`added_s` SHALL be G's `duration_s` minus that of the repo's last passed full merge gate of another ticket that started before the change's first one and has G's profile, and unknown without one. The result SHALL store G's `profile`, `like_gates` (the number of such earlier gates), and `wall_ref_ticket` and `wall_ref_start` (null without one). The budget log line, the epic notes and `orch metrics --tests` SHALL name G's profile and `like_gates` after `noise_s`.

#### Scenario: Reference from another profile
- **WHEN** G ran with `gate_workers` 4 and `nice` 10 in 929.9 s, the last earlier gate ran with `workers auto, nice 0` in 539.1 s, and no earlier gate has G's profile
- **THEN** `added_s` and `noise_s` are unknown, `like_gates` is 0, and the log line shows `wall - s` and names `workers 4, nice 10` and 0 earlier like gates

#### Scenario: Like reference before another profile
- **WHEN** G ran with `workers 4, nice 10` in 930 s, the earlier gates were 900 s with `workers 4, nice 10`, then 540 s with `workers auto, nice 0`
- **THEN** `added_s` is 30 and `wall_ref_ticket` names the 900 s gate's ticket

#### Scenario: Counts keep their reference
- **WHEN** no earlier gate has G's profile and R has a `tests` summary
- **THEN** `added_tests`, `added_e2e` and `est_s` are computed against R as before, and the over-budget decision is the same

#### Scenario: Older lines
- **WHEN** G and every earlier gate are lines without `gate_workers` and `nice`
- **THEN** the result has the same `added_s` and `noise_s` as before this change, and its profile is `workers auto, nice 0`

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
