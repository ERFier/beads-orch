## ADDED Requirements

### Requirement: Steps and release sub-steps log their start
The pipeline SHALL log `pipeline <db>: <step> started` when it enters a step and when a step resumes after a hold, not on the ticks of a waiting step. The `release` step SHALL log a start line for each sub-step it runs: `release: version`, `release: release gate and changelog on <branch>`, `release: merge into <release_branch>`, `release: tag v<version>` and `release: merge back into <base>`. A sub-step already recorded SHALL log nothing.

#### Scenario: Release with all sub-steps
- **WHEN** the `release` step of `app` releases `0.19.0` from `develop` into `main`
- **THEN** the log has, in this order, `pipeline app: release started`, the five sub-step start lines with `chore/release-0.19.0`, `main`, `v0.19.0` and `develop`, and then `pipeline app: release done: released v0.19.0`

#### Scenario: Waiting step
- **WHEN** the step `human:approve` of `app` returns `wait` on three ticks in a row
- **THEN** the log has `pipeline app: human:approve started` once

#### Scenario: Resumed release
- **WHEN** the `release` step resumes after a hold with the release commit already recorded
- **THEN** the log has `pipeline app: release started` again and no line `release: release gate and changelog on chore/release-0.19.0`

### Requirement: The release start is notified
Right before the release gate runs, the `release` step SHALL send one notification `pipeline <db>: release <version> started: running the release gate` through orch's notification path. A failed notification SHALL be logged as `pipeline <db>: notification failed: <Type>` and SHALL not change the step's outcome.

#### Scenario: Release gate starts
- **WHEN** the `release` step of `app` starts the release gate for `0.19.0`
- **THEN** one notification `pipeline app: release 0.19.0 started: running the release gate` is sent

#### Scenario: Notification fails
- **WHEN** the notification raises an error
- **THEN** the log has `pipeline app: notification failed: <Type>` and the release goes on
