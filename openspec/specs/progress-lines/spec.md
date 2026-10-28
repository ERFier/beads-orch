# progress-lines Specification

## Purpose
TBD - created by archiving change runtime-visibility. Update Purpose after archive.

## Requirements

### Requirement: Long phases log their start
`orch run` SHALL treat pipeline steps, release sub-steps, gates and agent runs as phases. A phase without an existing start line SHALL log `<subject>: <what> started`, with ` (usually <d>)` when an estimate exists. Gates and agent runs SHALL keep their existing start lines unchanged. Subjects SHALL be built only from ids, repo, step and tool names and versions that orch checked, never from ticket or agent text.

#### Scenario: Command step starts
- **WHEN** the pipeline of repo `app` enters the step `command:install`
- **THEN** the log has `pipeline app: command:install started` before the command runs

#### Scenario: Attempt gate keeps its line
- **WHEN** the attempt gate of ticket `app-12` starts
- **THEN** the log has `app-12: attempt gate started` exactly as before and no second start line for that gate

### Requirement: Running phases log a heartbeat
While a job runs, `orch run` SHALL log the innermost phase of each job every 300 s after its start: `<subject>: <what> still running after <d> (since <HH:MM:SS>, usually <d>)`, or `no estimate` in place of `usually <d>`. Outer phases SHALL not be reported while an inner phase runs. A failing heartbeat SHALL be logged and SHALL never stop the loop or a job.

#### Scenario: Release gate runs long
- **WHEN** the release gate of `app` runs inside the `release` step and 300 s pass on the clock
- **THEN** the log has one `still running after 5 min` line for the gate and none for the `release` step

#### Scenario: Short phase
- **WHEN** a phase ends before 300 s have passed
- **THEN** no heartbeat line is logged for it

#### Scenario: Heartbeat fails
- **WHEN** writing a heartbeat line raises an error
- **THEN** the log has `progress: heartbeat failed: <Type>` and the job runs on

### Requirement: Estimates come from the journal
The estimate of a phase SHALL be the median `duration_s` of the last ten journal lines of the same repo and type that match it: pipeline steps by step with outcome `done`, gates by stage with outcome `passed`, agent runs by kind and tool. Fewer than three such lines, a disabled or unreadable journal SHALL give no estimate. The journal SHALL be reread only when its size or mtime changed.

#### Scenario: Enough history
- **WHEN** the journal has five passed `release` gates of `app` lasting 600, 700, 720, 760 and 2000 s
- **THEN** the estimate of the next `app` release gate is 720 s

#### Scenario: Too little history
- **WHEN** the journal has two `done` lines for the step `command:install` of `app`
- **THEN** the step has no estimate and its lines say `no estimate` where an estimate would stand

#### Scenario: Other repo
- **WHEN** only repo `lib` has passed `release` gates in the journal
- **THEN** the release gate of `app` has no estimate
