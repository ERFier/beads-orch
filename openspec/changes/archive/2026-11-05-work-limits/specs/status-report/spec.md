## MODIFIED Requirements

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
