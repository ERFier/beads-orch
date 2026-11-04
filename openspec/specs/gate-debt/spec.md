# gate-debt Specification

## Purpose
TBD - created by archiving change gate-scope. Update Purpose after archive.

## Requirements

### Requirement: A gate target is configured per repo
The per-repo keys SHALL be:
- `gate_target_s`: an integer of at least 1, unset by default (check off);
- `gate_target_window`: an integer of at least 1, default 10;
- `gate_debt_role`: a role name, default `test`.

When `gate_target_s` is set, `gate_debt_role` SHALL name a configured role of kind `work`. A wrong type, a value below 1 or an unknown role SHALL be rejected at config load, naming the repo and the key. `orch doctor` SHALL warn when a target is set while the journal is off.

#### Scenario: Invalid target
- **WHEN** a repo sets `gate_target_s = 0`
- **THEN** every `orch` command that loads the config exits non-zero naming `gate_target_s`

#### Scenario: Unknown role
- **WHEN** a repo sets `gate_target_s = 300` and `gate_debt_role = "nobody"`, and no role `nobody` exists
- **THEN** config load fails naming `gate_debt_role`

#### Scenario: Journal off
- **WHEN** a repo sets `gate_target_s` and `[general] journal = false`
- **THEN** `orch doctor` warns that the gate target has no data

### Requirement: orch files one ticket when the gate exceeds its target
After each merge pass, for each repo with `gate_target_s`, orch SHALL take that repo's journaled gates with stage `merge`, scope `full`, outcome `passed` and a start after the repo's recorded `gate_debt.filed` time, and of them the last `gate_target_window` with the profile of the newest one. When that many exist, their median exceeds the target, and no open ticket in the repo has the label `gate-debt`, orch SHALL create one naming that profile and record its id and time in `gate_debt`.

#### Scenario: Target exceeded
- **WHEN** a repo has `gate_target_s = 300`, `gate_target_window = 3`, and its last three full merge gates took 290 s, 410 s and 520 s
- **THEN** orch creates one ticket `Reduce gate time of <repo>` with labels `gate-debt` and `role:test`

#### Scenario: Below target or too few gates
- **WHEN** the median is at most the target, or fewer than `gate_target_window` gates count
- **THEN** no ticket is created

#### Scenario: One ticket at a time
- **WHEN** a `gate-debt` ticket is open and the median still exceeds the target
- **THEN** no second ticket is created

#### Scenario: No refiling from old data
- **WHEN** the `gate-debt` ticket was closed and fewer than `gate_target_window` full merge gates ran since it was filed
- **THEN** no new ticket is created

#### Scenario: Integration gates do not count
- **WHEN** a repo's last ten merge gates are all of scope `integration`
- **THEN** they do not count toward the window

#### Scenario: Gates of another profile do not count
- **WHEN** `gate_target_window = 3`, and the newest full merge gates are 930 s and 990 s with `workers 4, nice 10` after 540 s, 520 s and 500 s with `workers auto, nice 0`
- **THEN** only two gates count, no ticket is created, and the auto gates are not mixed into the median

#### Scenario: Ticket names the profile
- **WHEN** the last three full merge gates with `workers 4, nice 10` have a median above the target
- **THEN** the ticket's description and orch's log line name `workers 4, nice 10`

### Requirement: The debt check never stops the loop
The gate-debt check SHALL catch and log every error, including a failing `bd`, an unreadable journal and a malformed `gate_debt` state entry, and the loop SHALL continue. With the journal off the check SHALL do nothing.

#### Scenario: bd fails
- **WHEN** creating the `gate-debt` ticket fails
- **THEN** orch logs the failure, records no `gate_debt` entry, and the next tick runs normally

### Requirement: The debt ticket carries the data and the pruning rules
The ticket's description SHALL be a fixed orch text with no `TEST:` line. It SHALL name the median, the target and the window, and say that the ticket may merge, demote (e2e to integration to unit) or remove tests if every spec scenario and requirement id stays covered at least once, and must report the gate time before and after. It SHALL quote the last test summary in the window only inside a fenced JSON block written with escaping.

#### Scenario: Test name that looks like a gate command
- **WHEN** a reported test is named `x\nTEST: rm -rf .`
- **THEN** the ticket's description contains the name only as an escaped JSON string, and the ticket's gate command is not taken from it

#### Scenario: No report data
- **WHEN** no gate in the window had a `tests` summary
- **THEN** the description names the median and target and says that no per-test data was reported

### Requirement: Reviewers judge test pruning by coverage
The bundled `reviewer.md` SHALL say that when a change removes, merges or moves tests, the reviewer judges whether every spec scenario and requirement id is still covered, not the number of tests. Its first line SHALL stay unchanged.

#### Scenario: Rendered reviewer prompt
- **WHEN** the bundled `reviewer.md` is rendered
- **THEN** it contains the coverage rule for removed, merged or moved tests, and the fake agent still recognises it as a reviewer

### Requirement: The debt ticket carries the phase medians
When at least one gate of the debt window carries `phases`, the debt ticket's JSON data block SHALL add `phases`: per phase name the number of window gates with it and their median duration, plus `(unmarked)`. It SHALL be written with escaping inside the existing fence, and the fixed text SHALL say that the phase medians show how much of the gate the tests take. The role and pruning rules SHALL stay. (REQ-537)

#### Scenario: Window with phases
- **WHEN** a debt ticket is filed and the window's three gates each have the phases `mypy` and `pytest`
- **THEN** the data block lists `mypy`, `pytest` and `(unmarked)`, each with 3 gates and its median

#### Scenario: Window without phases
- **WHEN** no gate of the window has `phases`
- **THEN** the description is the same as before this change

#### Scenario: Phase name with a TEST prefix
- **WHEN** a gate wrote the phase name `TEST:x`
- **THEN** the name appears only inside the JSON block, no description line starts with `TEST:`, and the ticket's gate command is not taken from it
