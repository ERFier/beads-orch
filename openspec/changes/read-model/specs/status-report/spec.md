## ADDED Requirements

### Requirement: Every change unit has a Changes line
REQ-619: The `Changes:` section of `orch status` SHALL have one line for each change-level unit that `Changes in flight:` names, and for each open record it lists today. A unit without a plan record SHALL show `not planned yet`. A unit that gets no change branch SHALL show `-` in the branch column. Every other line SHALL stay as today.

#### Scenario: Unit without a plan record
- **WHEN** the pipeline of `app`, which uses integration branches, holds change `y` in flight and `y` has no plan record yet
- **THEN** `orch status` prints `Changes in flight: app 1/1 (y)` and, under `Changes:`, the line `  feature/y  change y: not planned yet`

#### Scenario: Repo without integration branches
- **WHEN** `app` does not use integration branches and its pipeline holds the planned change `y` with epic `e` and two open tickets
- **THEN** `orch status` prints under `Changes:` the line `  -  change y (epic e): 2 open tickets`

#### Scenario: Planned change before its branch
- **WHEN** change `x` with epic `e` is planned with `integration: true`, has 10 open tickets, and no ticket has started
- **THEN** `orch status` prints `  feature/x  change x (epic e): 10 open tickets; not started (branch created with the first ticket)`

#### Scenario: No change units
- **WHEN** no pipeline holds a unit and no open record is listed
- **THEN** `orch status` prints no `Changes:` section
