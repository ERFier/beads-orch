# run-metrics Specification

## Purpose
Defines how orch captures token usage and cost of each agent run from the tool's own records, and how it reports runs, time and cost from the run journal.

## Requirements

### Requirement: Usage is read from the tool's records
After a run, a strategy that can read usage SHALL add to the run's journal line the input tokens, cached input tokens, cache-write tokens, output tokens, model names and cost in USD when the tool reports it. The Claude Code and Codex strategies SHALL provide such a reader; other strategies SHALL record no usage. The records SHALL be parsed as untrusted data: only known fields, numbers checked to be non-negative, a size limit per file, and no field used as a command, path to write, or argument.

#### Scenario: Claude Code run
- **WHEN** a Claude Code run with session id `s` ends and its transcript reports usage and a total cost
- **THEN** the run's journal line has the token counts, the model and the cost

#### Scenario: Tool without a reader
- **WHEN** a run with the generic strategy ends
- **THEN** its journal line has no usage fields, and the run is still journaled

#### Scenario: Malformed transcript
- **WHEN** the transcript has invalid JSON lines, negative numbers or is larger than the size limit
- **THEN** the bad parts are ignored, the run is journaled, and orch does not fail

### Requirement: orch metrics reports the journal
`orch metrics` SHALL sum the journal per change or epic, per ticket, per role, per tool and per day: number of runs, agent time, gate time, tokens, cost, and the share of runs with usage data. It SHALL also show per gate scope and gate profile the number of gates, the gate time and the median of non-reused gates. `--since <date>` SHALL limit the window, and `--csv <dir>` SHALL write one CSV file per table. Totals SHALL say when some runs have no usage data instead of reporting zero cost.

#### Scenario: Cost per change
- **WHEN** change `x` had 20 runs with usage and 2 without
- **THEN** `orch metrics` shows the cost of `x` and `20/22 runs with usage`

#### Scenario: Window
- **WHEN** the user runs `orch metrics --since 2026-10-17`
- **THEN** only journal lines that started on or after that date are summed

#### Scenario: Empty journal
- **WHEN** no `runs.jsonl` exists
- **THEN** `orch metrics` says there is no journal yet and exits 0

#### Scenario: Gate time per scope
- **WHEN** the journal holds 30 merge gates of scope `integration` and 1 of scope `full`
- **THEN** `orch metrics` shows one row per scope with the count, the total gate time and the median

#### Scenario: Gate time per profile
- **WHEN** the journal holds full merge gates of 500 s and 540 s without profile fields and of 930 s and 990 s with `gate_workers` 4 and `nice` 10
- **THEN** `orch metrics` shows two `full` rows, `workers auto, nice 0` with median 520 s and `workers 4, nice 10` with median 960 s, and `metrics-scope.csv` has the columns `gate_workers` and `nice`

### Requirement: orch metrics --tests reports test cost
`orch metrics --tests` SHALL show, from the gate lines with a `tests` summary in the `--since` window:
- the 20 slowest tests by mean time;
- the 20 slowest files;
- the time per group;
- per change, the median of its passed full merge gates, in order of the change's first gate;
- per change in the same order, the test budget result `gate_s`, `added_s`, `noise_s`, `est_s`, `added_tests` and `added_e2e`.

With `--csv <dir>` it SHALL write these tables. Without any summary it SHALL say so and exit 0.

#### Scenario: Slowest tests
- **WHEN** two gates reported test `a` with 10 s and 20 s and test `b` with 5 s
- **THEN** `orch metrics --tests` lists `a` with 15 s before `b`

#### Scenario: Trend per change
- **WHEN** changes `x` and later `y` each had full merge gates
- **THEN** the trend table lists `x` before `y` with the median duration of each

#### Scenario: No reports
- **WHEN** no gate line in the window has a `tests` field
- **THEN** `orch metrics --tests` says no gate reported tests and exits 0

#### Scenario: Budget per change
- **WHEN** change `y`'s full merge gate took 460 s with 1000 tests in `tests/e2e`, and the last full merge gate before `y` took 400 s with 980
- **THEN** the budget table lists `y` with `gate_s` 460, `added_s` 60 and `added_e2e` 20, and `--csv` writes `metrics-budget.csv`

#### Scenario: Estimate and noise per change
- **WHEN** change `y` has a known `est_s` and fewer than 3 earlier full merge gates
- **THEN** the budget table shows `y`'s `est_s` and `-` for its `noise_s`, and `metrics-budget.csv` has the columns `est_s` and `noise_s` with an empty `noise_s` cell

### Requirement: Change grouping makes at most one bd call per repo
`orch metrics` SHALL group journal lines by change with at most one `bd` call per repo per invocation, also with `--since` or `--tests`: one `bd list --all --limit 0 --json`, made only when an undotted, checked id of that repo needs its parent. A ticket SHALL map to its checked `parent` from the list, else to itself; a failed list maps the repo's tickets to themselves, without retry. orch SHALL NOT run `bd show` for grouping, pass a journal id to `bd`, or keep the map beyond the invocation.

#### Scenario: Many undotted tickets, one call
- **WHEN** the journal has lines for the undotted tickets `p-1`, `p-2` and `p-3` of repo `r`, and `bd list --all` in `r` gives `p-1` and `p-2` the parent `p-9`
- **THEN** `orch metrics` makes exactly one `bd` call in `r`, a `list --all --limit 0` call, and no `show` call
- **AND** the change table has one row `p-9` with the runs of `p-1` and `p-2`, and one row `p-3`

#### Scenario: Window and test tables
- **WHEN** the user runs `orch metrics --since <date>` or `orch metrics --tests` on the same journal
- **THEN** each invocation makes at most one `bd` call per repo, and the change names match those of `orch metrics`

#### Scenario: Only dotted ids
- **WHEN** every journal line of repo `r` names a dotted id such as `x.1`
- **THEN** `orch metrics` makes no `bd` call in `r` and groups the lines under `x`

#### Scenario: List fails
- **WHEN** `bd list --all` fails in repo `r` and the journal names the undotted tickets `p-1` and `p-2`
- **THEN** `orch metrics` makes one `bd` call in `r`, exits 0, and shows the rows `p-1` and `p-2`

#### Scenario: Unusable ids and parents
- **WHEN** a journal line names an id starting with `-` or a repo that is not configured, or the list gives a ticket the parent `--help`
- **THEN** no journal id appears in a `bd` argument, the ticket maps to itself, and `--help` appears nowhere in the output
