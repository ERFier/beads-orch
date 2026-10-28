## ADDED Requirements

### Requirement: The current activity is shown
`orch run` SHALL publish its running phases in `<data>/activity.json` with its pid, and remove the file when it ends. `orch status` SHALL print `Activity:` with one line per phase: subject, what, start time, elapsed time, and the estimate with the expected end or `no estimate`. It SHALL leave the block out when the file is missing, unreadable, empty or names a pid that is not alive, and SHALL write nothing.

#### Scenario: Release gate running
- **WHEN** `orch run` runs the release gate of `app` since 20:33 and the estimate is 12 min
- **THEN** `orch status` prints `Activity:`, a line for `pipeline app: release` and an indented line for the release gate with `since 20:33`, `usually 12 min` and `expected end 20:45`

#### Scenario: orch run was killed
- **WHEN** `<data>/activity.json` names a pid that is no longer alive
- **THEN** `orch status` prints no `Activity:` block

#### Scenario: Idle loop
- **WHEN** `orch run` runs and no phase is open
- **THEN** `orch status` prints no `Activity:` block and its other output is unchanged
