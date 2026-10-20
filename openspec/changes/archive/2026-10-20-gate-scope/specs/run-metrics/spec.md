## MODIFIED Requirements

### Requirement: orch metrics reports the journal
`orch metrics` SHALL sum the journal per change or epic, per ticket, per role, per tool and per day: number of runs, agent time, gate time, tokens, cost, and the share of runs with usage data. It SHALL also show per gate scope the number of gates, the gate time and the median of non-reused gates. `--since <date>` SHALL limit the window, and `--csv <dir>` SHALL write one CSV file per table. Totals SHALL say when some runs have no usage data instead of reporting zero cost.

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

## ADDED Requirements

### Requirement: orch metrics --tests reports test cost
`orch metrics --tests` SHALL show, from the gate lines with a `tests` summary in the `--since` window:
- the 20 slowest tests by mean time;
- the 20 slowest files;
- the time per group;
- per change, the median of its passed full merge gates, in order of the change's first gate.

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
