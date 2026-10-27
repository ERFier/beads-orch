## ADDED Requirements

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
