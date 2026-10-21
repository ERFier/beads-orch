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
For a change, orch SHALL take its last passed full merge gate G and the repo's last passed full merge gate R that started before the change's first one and belongs to another ticket. It SHALL compute `gate_s`, `added_s` (G minus R), and, only when both lines have a `tests` summary, `added_tests` and `added_e2e` (the difference in the count of the `test_budget_e2e_group` group, a missing group counting 0).

#### Scenario: Change adds tests
- **WHEN** R took 400 s with 4000 tests and 980 in group `tests/e2e`, and G took 460 s with 4100 tests and 1000 in that group
- **THEN** the change's budget result is `gate_s` 460, `added_s` 60, `added_tests` 100 and `added_e2e` 20

#### Scenario: No test summary
- **WHEN** R has no `tests` summary
- **THEN** `added_s` is computed and `added_tests` and `added_e2e` are unknown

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
A change SHALL exceed its budget when `added_s > test_budget_s`, or when `added_e2e` is known and greater than `test_budget_e2e`; an unset key never counts. orch SHALL then append a `Test budget exceeded` line to the epic's notes and, without an open `test-debt` ticket in the repo, create one candidate with labels `openspec-candidate` and `test-debt` and no `role:` label; otherwise it SHALL append the data to the open one's notes.

#### Scenario: Gate time over budget
- **WHEN** `test_budget_s = 30` and a change merge measures `added_s` 60
- **THEN** the epic's notes say the budget was exceeded, and one ticket `Pay test debt of change <name>` with labels `openspec-candidate` and `test-debt` exists

#### Scenario: Within budget
- **WHEN** `test_budget_s = 120`, `test_budget_e2e = 30` and the change measures `added_s` 60 and `added_e2e` 20
- **THEN** no note is appended and no ticket is created

#### Scenario: One open candidate
- **WHEN** a `test-debt` ticket is open and another change exceeds its budget
- **THEN** no second ticket is created and the open ticket's notes gain that change's data

#### Scenario: Never dispatched
- **WHEN** the `test-debt` candidate exists
- **THEN** orch never runs an agent on it, and the next ranking run receives it as a candidate

### Requirement: The candidate's text cannot inject a gate command
The candidate's description SHALL be a fixed orch text without a `TEST:` line, quoting the budget result and the change gate's `tests.groups` and `tests.slowest` only inside a fenced JSON block written with escaping. Notes SHALL quote data the same way. The change name in the title SHALL keep only `[A-Za-z0-9._-]`, cut to 60 characters.

#### Scenario: Test name that looks like a gate command
- **WHEN** a reported slow test is named `x\nTEST: rm -rf .`
- **THEN** the candidate's description contains the name only as an escaped JSON string, and `gitops.test_cmd` of the candidate is empty

### Requirement: The budget check never changes the merge
The budget check SHALL catch and log every error, including an unreadable journal, a malformed state record and a failing `bd`. It SHALL never change the change merge's result, the epic's close or the `merged` event. With the journal off it SHALL do nothing.

#### Scenario: bd fails
- **WHEN** creating the `test-debt` candidate fails
- **THEN** orch logs the failure, the change stays merged, the epic is closed, and the `merged` event is emitted
