## MODIFIED Requirements

### Requirement: Resource needs are estimated from the journal
orch SHALL estimate the memory and CPU need of an agent run or gate from the last ten journal lines of the same work (role kind or gate stage), repo and tool that carry `peak_rss_mb` and `cpu_s`: memory as their mean peak memory times 1.25, CPU as their mean CPU time per second of duration times 1.25. For a gate, where such lines with the active gate profile exist, only those SHALL count; otherwise lines of any profile. Without such a line the start SHALL have no estimate.

#### Scenario: Estimate from history
- **WHEN** the last merge gates of repo `app` peaked at 1000, 1200 and 1400 MB
- **THEN** the memory estimate of the next merge gate of `app` is 1500 MB

#### Scenario: No history
- **WHEN** no journal line of an `implement` run with tool `codex` in repo `app` has resource fields
- **THEN** that run has no estimate

#### Scenario: Gates of the active profile
- **WHEN** the active profile sets `gate_workers = 4`, and the last merge gates of `app` used 6 cores per second without a profile and 2 cores per second with `workers 4, nice 0`
- **THEN** the CPU estimate of the next merge gate of `app` is 2.5 cores

#### Scenario: No gate of the active profile yet
- **WHEN** the active profile sets `gate_workers = 4` and no merge gate of `app` with that profile has resource fields
- **THEN** the estimate uses the last merge gates of `app` of any profile, as before
