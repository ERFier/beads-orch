## ADDED Requirements

### Requirement: orch metrics splits by host
`orch metrics --host <h>` SHALL limit every table, also with `--since` and `--tests`, to the lines whose `host` is `h`, and `--host unknown` to lines without a valid `host`; another value SHALL exit 2. `orch metrics` SHALL show a host table: per host, the CPU model, memory and `cpus` of its newest gate line, its first and last start, runs and gates; `--csv` SHALL write `metrics-hosts.csv`. The scope table and `metrics-scope.csv` SHALL show each row's host.

#### Scenario: Two machines
- **WHEN** the journal holds 30 gates and 40 agent runs on host `a` and 5 gates and 8 agent runs on host `b`
- **THEN** `orch metrics` shows a host table with a row for `a` and one for `b` with their CPU model, memory, `cpus`, first and last start, runs and gates, and `--csv` writes `metrics-hosts.csv` with these columns

#### Scenario: Filter by host
- **WHEN** the user runs `orch metrics --host b --tests` on that journal
- **THEN** every table counts only the lines of host `b`

#### Scenario: Lines without a host
- **WHEN** the journal holds lines without `host` and the user runs `orch metrics --host unknown`
- **THEN** every table counts only those lines, and the host table shows them as `unknown`

#### Scenario: Host without lines
- **WHEN** the user runs `orch metrics --host c` and no line has host `c`
- **THEN** the command says there are no journal lines for host `c` and exits 0

#### Scenario: Invalid host argument
- **WHEN** the user runs `orch metrics --host "a b"`
- **THEN** the command exits 2 and names `--host`

#### Scenario: Scope rows per host
- **WHEN** the journal holds full merge gates of 490 s on host `a` and of 610 s on host `b`, all with 6 effective workers and `nice` 0
- **THEN** the scope table shows two `full` rows, one per host, and `metrics-scope.csv` has the column `host`
