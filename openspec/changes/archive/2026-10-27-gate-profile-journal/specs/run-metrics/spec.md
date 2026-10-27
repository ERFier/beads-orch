## MODIFIED Requirements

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
