## MODIFIED Requirements

### Requirement: Every gate is journaled and shown
Before an attempt or merge gate runs, the dispatcher SHALL log `<ticket>: attempt gate started` or `<ticket>: merge gate started`. When the gate ends, the result line SHALL include its duration in seconds. One JSON line SHALL be appended to `runs.jsonl` with: ticket, repo, stage (`attempt`, `merge`, `rerun`, `release`), scope (`attempt`, `integration`, `full`), command, start, end, outcome (`passed`, `failed`, `timeout`, `env`, `reused`), flaky, and an optional `tests` summary. A reused gate SHALL have outcome `reused` and no duration.

#### Scenario: Merge gate
- **WHEN** orch runs the merge gate for ticket `t` and it passes after 312 s
- **THEN** the console shows `t: merge gate started`, then a line with `passed in 312 s`, and `runs.jsonl` gains a gate line with stage `merge` and outcome `passed`

#### Scenario: Flaky gate
- **WHEN** a gate fails and passes on its rerun
- **THEN** the journal has a line for the first run (outcome `failed`), one for the rerun (stage `rerun`, outcome `passed`), and the rerun line is marked flaky

#### Scenario: Reused gate
- **WHEN** a gate is skipped because the same tree and command passed before
- **THEN** the journal has a gate line with outcome `reused`

#### Scenario: Scope recorded
- **WHEN** a member ticket merges into its change's integration branch and later the change merges into the base branch
- **THEN** the ticket's merge gate line has scope `integration` and the change merge's gate line has scope `full`

#### Scenario: Line from an older orch
- **WHEN** `runs.jsonl` holds a gate line with stage `merge` and no `scope`
- **THEN** every reader treats it as scope `full`

## ADDED Requirements

### Requirement: Gate test reports are summarised as untrusted data
After a merge or release gate, orch SHALL read at most 16 `*.xml` regular files of at most 8 MiB from the report directory, refuse any file containing `<!DOCTYPE`, and use only `testcase` elements with `name`, `classname`, `file`, `time` and `failure`/`error`/`skipped` children. It SHALL store `tests`: count, failed, skipped, seconds, the 20 slowest tests, the 30 slowest files and the time per group, with strings cut to 300 characters and no control characters.

#### Scenario: Summary from two reports
- **WHEN** a merge gate writes `par.xml` with 3 test cases and `serial.xml` with 1 into the report directory
- **THEN** the gate line's `tests` has count 4 and lists the slowest of them first

#### Scenario: Groups from paths
- **WHEN** test cases have the classnames `tests.unit.test_x` and `tests.e2e.test_y`
- **THEN** `tests.groups` has the entries `tests/unit` and `tests/e2e`

#### Scenario: Hostile report
- **WHEN** a report has a `<!DOCTYPE` with entities, a negative `time`, or a 9 MiB size
- **THEN** that file is skipped or the bad time counts as 0, the gate result is unchanged, and orch does not fail

#### Scenario: Bounded line
- **WHEN** a report has 5000 test cases with 2000-character names
- **THEN** the gate line holds at most 20 test names and 30 files, each at most 300 characters
