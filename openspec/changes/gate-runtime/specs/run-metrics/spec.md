## ADDED Requirements

### Requirement: orch metrics reports gate phases
`orch metrics` SHALL show the table "gate phases" from the gate lines with `phases` in the `--since` window: per repo, stage, scope and phase name the number of gates, the median and the total duration, plus a row `(unmarked)` for each gate's duration outside its phases, never below 0. `--csv <dir>` SHALL write `metrics-phases.csv`. Without any line with `phases` the table SHALL be left out. (REQ-536)

#### Scenario: Phase medians
- **WHEN** two full merge gates of 700 s and 800 s each have a phase `pytest` of 400 s and 500 s and a phase `docs` of 100 s
- **THEN** the table shows `pytest` with 2 gates and median 450 s, `docs` with median 100 s, and `(unmarked)` with median 250 s

#### Scenario: CSV
- **WHEN** the user runs `orch metrics --csv out` and gate lines carry phases
- **THEN** `out/metrics-phases.csv` has the columns `repo`, `stage`, `scope`, `phase`, `gates`, `median_s` and `total_s`

#### Scenario: No phases
- **WHEN** no gate line in the window has `phases`
- **THEN** `orch metrics` shows no phase table and its other tables as before
