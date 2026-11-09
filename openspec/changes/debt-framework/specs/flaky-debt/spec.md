## MODIFIED Requirements

### Requirement: orch files one ticket per flaky test
When a test's count reaches `flaky_debt_threshold` and no open ticket of that test exists, orch SHALL create `Fix flaky test <test>` with priority 1, type `bug` and labels `flaky-debt` and `role:<flaky_debt_role>`, record its id and time in `debt` under `flaky-debt`, the repo and the test, and log it. With an open ticket it SHALL create none and set the recorded time to the check's time. A check SHALL file at most three tickets per repo, highest count first. (REQ-558)

#### Scenario: Threshold reached
- **WHEN** a repo has `flaky_debt_threshold = 3` and `tests/a.py::t[gitlab]` passed only on its rerun in three gates within the window
- **THEN** orch creates one ticket `Fix flaky test tests/a.py::t` with priority 1, type `bug` and labels `flaky-debt` and `role:impl-complex`, and logs a line naming the ticket, the test and the count

#### Scenario: Below threshold
- **WHEN** `flaky_debt_threshold = 3` and a test has two flakes within the window
- **THEN** no ticket is created

#### Scenario: One ticket per test at a time
- **WHEN** the ticket of `tests/a.py::t` is open and the test flakes three more times
- **THEN** no second ticket is created, and after that ticket closes, a new one needs three new flakes

#### Scenario: No refiling from old data
- **WHEN** the ticket of `tests/a.py::t` was closed and fewer than `flaky_debt_threshold` of its flakes started after its recorded time
- **THEN** no new ticket is created

#### Scenario: At most three per check
- **WHEN** five tests reach the threshold in the same check and none has an open ticket
- **THEN** that check files three tickets, those with the highest counts, and a later check files the other two

#### Scenario: Check off
- **WHEN** a repo sets no `flaky_debt_threshold`
- **THEN** orch files no flaky-test ticket for it, however many flakes the journal holds

### Requirement: The flaky-debt check never stops the loop
The flaky-debt check SHALL catch and log every error, including a failing `bd`, an unreadable journal and a malformed `flaky-debt` entry in `debt`, and the loop SHALL continue. A malformed entry SHALL count as absent. With the journal off the check SHALL do nothing. (REQ-560)

#### Scenario: bd fails
- **WHEN** creating a flaky-test ticket fails
- **THEN** orch logs the failure, records no `debt` entry for that test, and the next tick runs normally

#### Scenario: Malformed state
- **WHEN** the `debt` entry of a flaky test holds a string where an object with `ticket` and `filed` belongs
- **THEN** orch logs that the entry is ignored and counts as if no time were recorded
