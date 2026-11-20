# gate-debt Specification

## Purpose
TBD - created by archiving change gate-scope. Update Purpose after archive.

## Requirements

### Requirement: A gate target is configured per repo
The per-repo keys SHALL be:
- `gate_target_s`: an integer of at least 1, unset by default (check off);
- `gate_target_window`: an integer of at least 1, default 10;
- `gate_trend_pct`: an integer from 1 to 1000, unset by default (trend off);
- `gate_debt_role`: a role name, default `test`, ignored since the debt framework.

When `gate_target_s` is set, `gate_debt_role` SHALL name a configured role of kind `work`. A wrong type, a value out of range or an unknown role SHALL fail config load naming the repo and the key. `orch doctor` SHALL warn when a target is set while the journal is off, when `gate_debt_role` is set (ignored), and when `gate_trend_pct` is set without `gate_target_s` (no effect).

#### Scenario: Invalid target
- **WHEN** a repo sets `gate_target_s = 0`
- **THEN** every `orch` command that loads the config exits non-zero naming `gate_target_s`

#### Scenario: Unknown role
- **WHEN** a repo sets `gate_target_s = 300` and `gate_debt_role = "nobody"`, and no role `nobody` exists
- **THEN** config load fails naming `gate_debt_role`

#### Scenario: Journal off
- **WHEN** a repo sets `gate_target_s` and `[general] journal = false`
- **THEN** `orch doctor` warns that the gate target has no data

#### Scenario: Role set
- **WHEN** a repo sets `gate_target_s = 300` and `gate_debt_role = "test"`
- **THEN** the config loads, and `orch doctor` warns that `gate_debt_role` is ignored

#### Scenario: Invalid trend
- **WHEN** a repo sets `gate_trend_pct = 0`, `gate_trend_pct = 1001` or `gate_trend_pct = "25"`
- **THEN** every `orch` command that loads the config exits non-zero naming `gate_trend_pct`

#### Scenario: Trend without a target
- **WHEN** a repo sets `gate_trend_pct = 25` and no `gate_target_s`
- **THEN** the config loads, `orch doctor` warns that `gate_trend_pct` has no effect without `gate_target_s`, and no gate-debt finding is filed

### Requirement: orch files one ticket when the gate exceeds its target
After each merge pass, for each repo with `gate_target_s`, the `gate-debt` detector SHALL take that repo's journaled gates with stage `merge`, scope `full`, outcome `passed` and a start after the repo's recorded `filed` time in `debt`, and of them the last `gate_target_window` with the newest one's profile. When that many exist and their median exceeds the target, orch SHALL file one candidate naming that profile under the orch-key `gate-debt:<db>`. A median at most the target SHALL file nothing unless the trend of REQ-752 counts.

#### Scenario: Target exceeded
- **WHEN** a repo has `gate_target_s = 300`, `gate_target_window = 3`, and its last three full merge gates took 290 s, 410 s and 520 s
- **THEN** orch creates one ticket `Reduce gate time of <repo>` with labels `openspec-candidate` and `gate-debt`, priority 1 and no `role:` label

#### Scenario: Below target or too few gates
- **WHEN** `gate_trend_pct` is unset, and the median is at most the target, or fewer than `gate_target_window` gates count
- **THEN** no ticket is created

#### Scenario: One ticket at a time
- **WHEN** a ticket with the orch-key `gate-debt:<db>` is open and the median still exceeds the target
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
The gate-debt detector SHALL run under the debt framework's error handling: every error, including a failing `bd`, an unreadable journal and a malformed `debt` entry of `gate-debt`, SHALL be caught and logged, and the loop SHALL continue. A malformed entry SHALL count as absent. With the journal off the check SHALL do nothing.

#### Scenario: bd fails
- **WHEN** creating the `gate-debt` ticket fails
- **THEN** orch logs the failure, records no `gate-debt` entry in `debt`, and the next tick runs normally

### Requirement: The debt ticket carries the data and the pruning rules
The candidate's description SHALL be orch's debt text frame with no `TEST:` line. Its `Target:` line SHALL name the median, the target and the window. Its scope SHALL allow merging, demoting (e2e to integration to unit) or removing tests while every spec scenario and requirement id stays covered, and changing the gate configuration, and say orch measures after the merge. It SHALL quote the window's last test summary only in the escaped JSON block.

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
When at least one gate of the debt window carries `phases`, the debt candidate's JSON data block SHALL add `phases`: per phase name the number of window gates with it and their median duration, plus `(unmarked)`. It SHALL be written with escaping inside the existing fence, and the diagnosis SHALL say that the phase medians show how much of the gate the tests take. The scope rules SHALL stay. (REQ-537)

#### Scenario: Window with phases
- **WHEN** a debt ticket is filed and the window's three gates each have the phases `mypy` and `pytest`
- **THEN** the data block lists `mypy`, `pytest` and `(unmarked)`, each with 3 gates and its median

#### Scenario: Window without phases
- **WHEN** no gate of the window has `phases`
- **THEN** the data block has no `phases` key and the rest of the description is unchanged

#### Scenario: Phase name with a TEST prefix
- **WHEN** a gate wrote the phase name `TEST:x`
- **THEN** the name appears only inside the JSON block, no description line starts with `TEST:`, and the ticket's gate command is not taken from it

### Requirement: A rising gate median files the gate-debt candidate before the target is crossed
REQ-752: With `gate_target_s` and `gate_trend_pct` set and the window's median at most the target, the `gate-debt` detector SHALL take the `gate_target_window` gates of the same profile directly before the window, under the same filters. When that many exist and the window's median exceeds theirs by more than `gate_trend_pct` percent, it SHALL file the gate-debt candidate under `gate-debt:<db>`, which requests an architecture review as any new one does.

#### Scenario: Rise below the target
- **WHEN** a repo has `gate_target_s = 900`, `gate_target_window = 3`, `gate_trend_pct = 25`, and its last six full merge gates of one profile took 440 s, 460 s, 470 s, 600 s, 700 s and 740 s
- **THEN** orch creates one candidate `Reduce gate time of <repo>` with labels `openspec-candidate` and `gate-debt`, priority 1 and no `role:` label

#### Scenario: Small rise
- **WHEN** the same repo's last six gates took 440 s, 460 s, 470 s, 480 s, 500 s and 520 s
- **THEN** no candidate is created

#### Scenario: Trend off
- **WHEN** `gate_trend_pct` is unset and the last six gates are those of "Rise below the target"
- **THEN** no candidate is created

#### Scenario: Too few gates for two windows
- **WHEN** `gate_trend_pct = 25`, `gate_target_window = 3`, and only five full merge gates of the newest profile started after the last filing
- **THEN** no candidate is created

#### Scenario: Previous window of another profile
- **WHEN** the three gates before the window have another profile than the window
- **THEN** they do not count, and no candidate is created from the trend

#### Scenario: Open candidate reused
- **WHEN** a ticket with the orch-key `gate-debt:<db>` is open and the rise still counts
- **THEN** no second ticket is created and the journal gets a `debt` line with outcome `reused`

#### Scenario: Review requested
- **WHEN** a repo sets `architecture_review = { on = ["debt"] }`, one change merged since the last review, and a trend finding creates a new candidate
- **THEN** `debt:gate-debt` is recorded and a review is due

### Requirement: The gate-debt candidate names the trend
REQ-753: When a full previous window exists, the gate-debt candidate's JSON block SHALL add `trend` with `previous_median_s`, `median_s`, `rise_pct` (whole numbers, the rise possibly negative) and `window`; without one it SHALL have no `trend` key. A trend finding's `Target:` line SHALL name the target, the median, the rise and `gate_trend_pct`, and its diagnosis SHALL first name the rise as a structural signal for the architecture review.

#### Scenario: Trend finding text
- **WHEN** the finding of "Rise below the target" is filed
- **THEN** the data block has `trend` with `previous_median_s` 460, `median_s` 700, `rise_pct` 52 and `window` 3, the `Target:` line names `gate_trend_pct`, and the diagnosis's first line names a structural signal for the architecture review

#### Scenario: Threshold finding with a previous window
- **WHEN** a finding over the target is filed and a full previous window of the same profile exists
- **THEN** its data block has `trend`, and its `Target:` line and diagnosis are those of a threshold finding

#### Scenario: No previous window
- **WHEN** a finding over the target is filed and fewer than two windows of gates exist
- **THEN** the data block has no `trend` key and the rest of the description is unchanged
