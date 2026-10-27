## ADDED Requirements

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

## MODIFIED Requirements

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
