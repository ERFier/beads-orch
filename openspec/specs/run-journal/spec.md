# run-journal Specification

## Purpose
Defines the record orch keeps of every agent run and every gate it executes, the console lines that show a gate while it runs, and the command that finds a ticket's runs again.

## Requirements

### Requirement: Every agent run is journaled
After each agent run, including continuation and rerun runs, the dispatcher SHALL append one JSON line to `runs.jsonl` in its data directory with: ticket, repo, role, kind, tool, provider, model, attempt number, session id (or null), start and end time, exit code, failure class (or null), result status (or null), the path of the run's log file, and the transcript path when the tool's strategy can name it.

#### Scenario: A finished run
- **WHEN** an implementer run for ticket `t` ends with a valid result
- **THEN** `runs.jsonl` gains a line for `t` with role, tool, start, end, exit code 0, result status `done` and the log path

#### Scenario: A run that timed out
- **WHEN** an agent run for `t` is killed by the timeout
- **THEN** its line has failure class `timeout` and an end time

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

### Requirement: The journal is local, append-only and safe to read
The journal SHALL be appended under the dispatcher's existing state lock so concurrent commands do not interleave lines. It SHALL hold no prompt text, no agent output and no environment values. A malformed or truncated line SHALL be skipped by every reader. `[general] journal = false` SHALL turn journaling off; the key SHALL default to true and accept only booleans.

#### Scenario: Damaged line
- **WHEN** `runs.jsonl` contains a truncated last line
- **THEN** `orch logs` and `orch metrics` skip it and report the other lines

#### Scenario: Journal off
- **WHEN** `[general] journal = false`
- **THEN** no `runs.jsonl` is written, gate lines are still logged, and `orch logs` says the journal is off

### Requirement: orch logs finds a ticket's runs
`orch logs <ticket>` SHALL list the ticket's journaled agent runs and gates in time order with number, kind, tool, start, duration and outcome. `orch logs <ticket> --last` and `--run N` SHALL print that run's log file and its transcript path. An unknown ticket or run number SHALL exit non-zero with a message.

#### Scenario: Listing runs
- **WHEN** ticket `t` had an implementer run, an attempt gate, a review run and a merge gate
- **THEN** `orch logs t` lists the four entries in order with their durations

#### Scenario: Unknown run number
- **WHEN** the user runs `orch logs t --run 9` and `t` has three runs
- **THEN** the command exits non-zero and names the valid range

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

### Requirement: Agent and gate lines record resource use
Each agent line and each gate line that ran a process SHALL carry `peak_rss_mb`, the largest sampled sum of the resident memory of the run's process group, and `cpu_s`, the CPU time of the group leader and its waited-for descendants. A value orch cannot measure on the platform SHALL be null. A reused gate SHALL carry neither. Readers SHALL treat a line without the fields as having null values.

#### Scenario: Gate on Linux
- **WHEN** a merge gate runs on Linux and its process group peaks at about 900 MB
- **THEN** its journal line has a `peak_rss_mb` near 900 and a positive `cpu_s`

#### Scenario: Line from an older orch
- **WHEN** `runs.jsonl` holds an agent line without `peak_rss_mb` and `cpu_s`
- **THEN** `orch logs`, `orch metrics` and the estimates read it, and the estimates do not use it

#### Scenario: Platform without readings
- **WHEN** an agent run ends on Windows
- **THEN** its line has `peak_rss_mb` and `cpu_s` set to null

### Requirement: Gate lines record the gate profile
Each gate line SHALL carry `gate_workers`, the `ORCH_GATE_WORKERS` value orch set for that run or null, and `nice`, the niceness orch asked for or 0; a reused line SHALL carry the values active when the gate was due. Readers SHALL treat a line without the fields as `gate_workers` null and `nice` 0, and a line with a bool, a non-integer or an out-of-range value as matching no profile.

#### Scenario: Gate under an office-hours profile
- **WHEN** the active profile sets `gate_workers = 4` and `nice = 10` and a merge gate runs
- **THEN** its gate line has `gate_workers` 4 and `nice` 10, and the recorded command and reuse fingerprint are the same as without the profile

#### Scenario: Gate without a profile
- **WHEN** no profile is active and a merge gate runs
- **THEN** its gate line has `gate_workers` null and `nice` 0

#### Scenario: Reused gate
- **WHEN** a gate is reused while the active profile sets `gate_workers = 4`
- **THEN** its gate line with outcome `reused` has `gate_workers` 4 and no resource fields

#### Scenario: Line from an older orch
- **WHEN** `runs.jsonl` holds a gate line without `gate_workers` and `nice`
- **THEN** every reader treats it as `workers auto, nice 0`

#### Scenario: Malformed profile value
- **WHEN** a gate line has `gate_workers` `true` or `nice` 40
- **THEN** no comparison of like gates uses it, and `orch metrics` shows its profile as `unknown`

### Requirement: Gate lines name the rules that chose their command
A gate line whose command was chosen by gate rules SHALL carry the field `rules`, the names of the matching rules in config order; other gate lines SHALL NOT carry it. The gate-debt window and the test budget SHALL skip gate lines that carry `rules`. Readers SHALL treat a line without `rules` as a line of the stage's command.

#### Scenario: Rule gate journaled
- **WHEN** a standalone ticket's merge gate runs the command of rule `docs` and passes
- **THEN** its gate line has stage `merge`, scope `full` and `rules` `["docs"]`

#### Scenario: Full gate journaled
- **WHEN** a merge gate runs `test_command`
- **THEN** its gate line has no `rules` field

#### Scenario: Debt window skips rule gates
- **WHEN** a repo sets `gate_target_s = 300`, and the last ten passed full merge gates are five `test_command` runs of 400 s and five rule gates of 20 s
- **THEN** the debt window holds only the five 400 s lines

#### Scenario: Budget skips rule gates
- **WHEN** a change's merge gates include a passed rule gate
- **THEN** that line does not count as a full merge gate of the change's test budget
