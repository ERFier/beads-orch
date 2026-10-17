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
Before an attempt gate or a merge gate runs, the dispatcher SHALL log `<ticket>: attempt gate started` or `<ticket>: merge gate started`. When the gate ends, the result line SHALL include its duration in seconds, and one JSON line SHALL be appended to `runs.jsonl` with: ticket, repo, stage (`attempt`, `merge`, `rerun`), command, start, end, outcome (`passed`, `failed`, `timeout`, `env`, `reused`) and whether it was flaky. A reused gate SHALL be journaled with outcome `reused` and no duration.

#### Scenario: Merge gate
- **WHEN** orch runs the merge gate for ticket `t` and it passes after 312 s
- **THEN** the console shows `t: merge gate started`, then a line with `passed in 312 s`, and `runs.jsonl` gains a gate line with stage `merge` and outcome `passed`

#### Scenario: Flaky gate
- **WHEN** a gate fails and passes on its rerun
- **THEN** the journal has a line for the first run (outcome `failed`), one for the rerun (stage `rerun`, outcome `passed`), and the rerun line is marked flaky

#### Scenario: Reused gate
- **WHEN** a gate is skipped because the same tree and command passed before
- **THEN** the journal has a gate line with outcome `reused`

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
