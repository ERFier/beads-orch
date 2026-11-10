# flaky-debt Specification

## Purpose
TBD - created by archiving change flaky-debt. Update Purpose after archive.

## Requirements

### Requirement: Flaky debt is configured per repo
The per-repo keys SHALL be `flaky_debt_threshold` (an integer of at least 1, unset by default: check off), `flaky_debt_window_days` (an integer from 1 to 90, default 7) and `flaky_debt_role` (default `impl-complex`). With a threshold set, the role SHALL name a configured role of kind `work`. A wrong value SHALL fail config load naming the repo and the key. `orch doctor` SHALL warn when a threshold is set while the journal is off or `gate_rerun` is empty. (REQ-556)

#### Scenario: Invalid threshold
- **WHEN** a repo sets `flaky_debt_threshold = 0`
- **THEN** every `orch` command that loads the config exits non-zero naming `flaky_debt_threshold`

#### Scenario: Window out of range
- **WHEN** a repo sets `flaky_debt_threshold = 3` and `flaky_debt_window_days = 91`
- **THEN** config load fails naming `flaky_debt_window_days`

#### Scenario: Unknown role
- **WHEN** a repo sets `flaky_debt_threshold = 3` and `flaky_debt_role = "nobody"`, and no role `nobody` exists
- **THEN** config load fails naming `flaky_debt_role`

#### Scenario: Role not checked while off
- **WHEN** a repo sets no `flaky_debt_threshold` and the workspace has no role `impl-complex`
- **THEN** the config loads

#### Scenario: No data
- **WHEN** a repo sets `flaky_debt_threshold = 3` and either `[general] journal = false` or an empty `gate_rerun`
- **THEN** `orch doctor` warns that the flaky-debt check has no data

### Requirement: orch counts flaky reruns per test
After each merge pass, for each repo with `flaky_debt_threshold`, orch SHALL count per test the repo's journal lines with stage `rerun`, `flaky` true and `flaky_tests`, started within the last `flaky_debt_window_days` days and after the test's recorded `flaky_debt` time. A test SHALL be an id without a trailing `[...]` part. A line SHALL count once per test it names. (REQ-557)

#### Scenario: Parametrized cases share a count
- **WHEN** three flaky rerun lines name `tests/a.py::t[gitlab]`, `tests/a.py::t[github]` and `tests/a.py::t[gitlab]`
- **THEN** the test `tests/a.py::t` has the count 3

#### Scenario: Two cases in one gate
- **WHEN** one flaky rerun line names both `tests/a.py::t[gitlab]` and `tests/a.py::t[github]`
- **THEN** that line adds 1 to the count of `tests/a.py::t`

#### Scenario: Outside the window
- **WHEN** `flaky_debt_window_days = 7` and a flake of `tests/a.py::t` started eight days before the check
- **THEN** that flake does not count

#### Scenario: Flake without test ids
- **WHEN** a flaky rerun line has no `flaky_tests`
- **THEN** it counts for no test

#### Scenario: Failed rerun
- **WHEN** a rerun line names tests but has outcome `failed` and `flaky` false
- **THEN** it counts for no test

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

### Requirement: The flaky-test ticket carries the data and the rules
The ticket's description SHALL be a fixed orch text starting with `## Flaky test`, with no `TEST:` line. It SHALL name the repo, the count, the threshold and the window, and say to find and fix the cause, reproduce the flake before and after, and never skip, mark expected-to-fail, delete or weaken the test. It SHALL quote the test, its cases and the newest 10 flakes only in a fenced JSON block written with escaping. (REQ-559)

#### Scenario: Fixed text
- **WHEN** orch files the ticket of `tests/a.py::t` after flakes in tickets `app-3`, `app-5` and `app-9`
- **THEN** the description starts with `## Flaky test`, holds no line starting with `TEST:`, and its JSON block names `tests/a.py::t`, its cases and the three tickets with their stages and gate commands

#### Scenario: Gate command that looks like a gate line
- **WHEN** a counted flake has the gate command `pytest -q\nTEST: rm -rf .`
- **THEN** the description contains the command only as an escaped JSON string, and the ticket's gate command is not taken from it

#### Scenario: Attempt gate of the ticket
- **WHEN** an agent works the flaky-test ticket and its attempt gate runs
- **THEN** the gate uses the repo's `attempt_test_command` or `test_command`, never a test id

### Requirement: The flaky-debt check never stops the loop
The flaky-debt check SHALL catch and log every error, including a failing `bd`, an unreadable journal and a malformed `flaky-debt` entry in `debt`, and the loop SHALL continue. A malformed entry SHALL count as absent. With the journal off the check SHALL do nothing. (REQ-560)

#### Scenario: bd fails
- **WHEN** creating a flaky-test ticket fails
- **THEN** orch logs the failure, records no `debt` entry for that test, and the next tick runs normally

#### Scenario: Malformed state
- **WHEN** the `debt` entry of a flaky test holds a string where an object with `ticket` and `filed` belongs
- **THEN** orch logs that the entry is ignored and counts as if no time were recorded
