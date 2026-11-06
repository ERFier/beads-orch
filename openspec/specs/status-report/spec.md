# status-report Specification

## Purpose
Defines what `orch status` reports about work in flight, so the operator can see where every unfinished ticket is waiting and what orch is doing right now.

## Requirements

### Requirement: Tickets in review and waiting are listed
`orch status` SHALL list, per repo:
- each ticket that carries `awaiting-review`, with the id of its open review ticket (`<ticket> → review <review>`);
- each ticket that carries `ready-to-merge`;
- each ticket blocked by an open question, with the question id and its answerer;
- each ticket that carries `awaiting-repo`, with the repo it waits for.

A section with no ticket SHALL be left out.

#### Scenario: Ticket in review
- **WHEN** ticket `6rs.1` carries `awaiting-review` and review ticket `6rs.12` is open for it
- **THEN** `orch status` prints a line with `6rs.1 → review 6rs.12`

#### Scenario: Ticket waiting for an answer
- **WHEN** ticket `t` is blocked by open question `q` for the human
- **THEN** `orch status` lists `t` with `q` and `human`

#### Scenario: Nothing in flight
- **WHEN** no ticket is in review, ready to merge, waiting for an answer or for a repo
- **THEN** `orch status` prints none of these sections

### Requirement: Stage counts and ages
`orch status` SHALL print the number of ready tickets per dispatch stage (review, rework, in-flight, new) and, for each non-empty stage, the age of its oldest ticket since that ticket last changed status. It SHALL also print the WIP count of the loop: the tickets in review, the tickets queued for merge, the tickets being merged when there are any, marked as not counted (REQ-576), the running new work (REQ-548), the configured `wip_limit`, and whether the limit currently holds back new work.

#### Scenario: Pipeline summary
- **WHEN** two reviews and three new tickets are ready, and three tickets carry `awaiting-review` with `wip_limit = 2`
- **THEN** `orch status` shows 2 in the review stage, 3 in the new stage, each with the age of its oldest ticket, and `in review 3, queued for merge 0, new running 0, limit 2: new work held`

#### Scenario: Held by running new work
- **WHEN** one ticket carries `ready-to-merge` and is not being merged, one new ticket runs, and `wip_limit = 2`
- **THEN** `orch status` shows `in review 0, queued for merge 1, new running 1, limit 2: new work held`

#### Scenario: Merging ticket shown apart
- **WHEN** one ticket carries `awaiting-review`, ticket `t` carries `ready-to-merge` and a merge job names it in `merging`, no new work runs, and `wip_limit = 2`
- **THEN** `orch status` shows `in review 1, queued for merge 0 (+1 merging, not counted), new running 0, limit 2`, without `new work held`

### Requirement: Expedited roots are shown
`orch status` SHALL list every expedited root in the order it goes first, with the number of its open tickets. When at least one root is listed, it SHALL add that expedite only reorders and does not stop other work.

#### Scenario: One expedited change
- **WHEN** change `x` is expedited and has four open tickets
- **THEN** `orch status` shows `Expedited: x (4 open)` and `expedite reorders only; other work still starts`

#### Scenario: No marks
- **WHEN** no root is expedited
- **THEN** `orch status` shows no expedite line

### Requirement: The current step names the ticket it works on
While `orch run` merges a ticket after an approved review, the step it reports (the running marker and `orch status`) SHALL name the ticket being merged and that a merge is running, not only the review ticket that started the step. Older state files without this information SHALL still load.

#### Scenario: Merge gate after a review
- **WHEN** review `r` of ticket `t` is approved and orch runs the merge gate for `t`
- **THEN** `orch status` shows that `r` is merging `t`

#### Scenario: Older state file
- **WHEN** a `state.json` written by an older orch has a running marker without the merged ticket
- **THEN** `orch status` and `orch run` read it without error

### Requirement: Approvals waiting for the loop are shown
`orch status` and `orch pending` SHALL show, next to each `ready-to-merge` ticket or epic with a recorded approval, who approved it and when, and that `orch run` merges it at its next pass.

#### Scenario: Approved ticket before the next pass
- **WHEN** the user has run `orch approve T` and `orch run` has not made a pass since
- **THEN** `orch status` and `orch pending` list T with the approving user, the time and that the loop merges it next

### Requirement: Running jobs and waiting starts are shown
`orch status` SHALL list, with the limits `max_parallel` and `max_gates`, every running job of `orch run` with its id, kind, ticket or target, start time and the agent run or gate it is in, and every waiting start with its reason and estimates. Without running jobs it SHALL say `Jobs: none`. It SHALL read this from orch's data directory and SHALL start or write nothing.

#### Scenario: Two jobs and a waiting gate
- **WHEN** a ticket job for `app-12` and a merge job for `app/develop` run, and `app-14`'s attempt gate waits for `max_gates`
- **THEN** `orch status` lists both jobs and `app-14 attempt gate: max_gates 1 reached`

#### Scenario: No job runs
- **WHEN** `orch run` is not running or runs no job
- **THEN** `orch status` prints `Jobs: none`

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

### Requirement: Changes in flight are shown
`orch status` SHALL print one line `Changes in flight: <db> <n>/<max> (<name>, ...)` for each repo with a pipeline whose units hold or wait for a change slot (REQ-571), where `<max>` is the repo's `max_changes` and each name is the change name of its plan record (`bugs-<name>` for a bug batch, `replan-<ticket>` for a mini change). Waiting units SHALL follow as `; waiting: <name>, ...` in grant order. It SHALL print no such line for a repo without such units.

#### Scenario: Two changes in flight
- **WHEN** the pipeline of `app` with `max_changes = 2` records changes `y` and `z` in flight
- **THEN** `orch status` prints `Changes in flight: app 2/2 (y, z)`

#### Scenario: None in flight
- **WHEN** no pipeline records a change in flight
- **THEN** `orch status` prints no `Changes in flight:` line

#### Scenario: Every kind and a waiting unit
- **WHEN** `app` has `max_changes = 2`, change `y` and mini change `replan/app-7` hold slots, and bug batch `gate-output` waits
- **THEN** `orch status` prints `Changes in flight: app 2/2 (y, replan-app-7); waiting: bugs-gate-output`

#### Scenario: Over the limit
- **WHEN** `app` has `max_changes = 1`, change `y` holds a slot, and expedited change `x` was planned over the limit
- **THEN** `orch status` prints `Changes in flight: app 2/1 (y, x)`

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
