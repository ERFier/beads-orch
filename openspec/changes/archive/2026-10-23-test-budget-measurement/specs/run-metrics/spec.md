## MODIFIED Requirements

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
