## MODIFIED Requirements

### Requirement: Limit on unfinished work
The dispatcher SHALL start a stage-4 ticket that is not expedited only while the WIP count is below `[general] wip_limit`. The WIP count is the tickets with `awaiting-review` or `ready-to-merge` in all repos, except those being merged (REQ-576), plus the running new work (REQ-548). Each start in a pass SHALL add one. Stages 1 to 3 and expedited tickets SHALL still run. `wip_limit` SHALL default to 2, and `0` SHALL disable the limit. A hold SHALL be logged once per change of the counted set.

#### Scenario: New work waits for reviews
- **WHEN** `wip_limit` is 2, three tickets carry `awaiting-review`, and the only ready ticket is a new implementation ticket
- **THEN** the dispatcher starts no ticket in that pass and logs `new work waits: 3 in review, 0 queued for merge, 0 new running, wip_limit 2`

#### Scenario: Limit reached by waiting tickets
- **WHEN** `wip_limit` is 2, two tickets carry `awaiting-review`, no new work runs, and a new implementation ticket is ready
- **THEN** the dispatcher does not start it

#### Scenario: Burst after a merge
- **WHEN** `wip_limit` is 2 and `max_parallel` is 4, one ticket carries `ready-to-merge` and is not being merged, no new work runs, and three new tickets are ready
- **THEN** the pass starts exactly one of them, and the next pass starts none while that ticket runs

#### Scenario: Rework still runs
- **WHEN** the limit holds new work and a ticket that a review sent back is ready
- **THEN** the dispatcher starts the sent-back ticket

#### Scenario: Limit off
- **WHEN** `wip_limit = 0` and five tickets carry `awaiting-review`
- **THEN** the dispatcher starts a ready new implementation ticket

#### Scenario: Older config
- **WHEN** an `orch.toml` without `wip_limit` is loaded
- **THEN** the config loads and the limit is 2

#### Scenario: Invalid value
- **WHEN** `wip_limit` is negative, a float, a string or a boolean
- **THEN** `orch run` exits 2 with an error naming `wip_limit`, before any `bd` write

## ADDED Requirements

### Requirement: The ticket being merged does not count toward the WIP limit
A `ready-to-merge` ticket that a running merge job names in its `merging` field (its merge, merge gate included) SHALL NOT count toward `wip_limit`. Every other `ready-to-merge` ticket SHALL count, whether queued for the merge queue or waiting for a human. The hold line SHALL read `new work waits: <a> in review, <q> queued for merge (+<m> merging, not counted), <k> new running, wip_limit <n>`, with the parenthesis only when `m` is at least 1. (REQ-576)

#### Scenario: Merging ticket not counted
- **WHEN** `wip_limit` is 2, one ticket carries `awaiting-review`, ticket `t` carries `ready-to-merge` and a merge job names `t` in `merging`, no new work runs, and a new ticket is ready
- **THEN** the dispatcher starts the new ticket

#### Scenario: Queued merge counts
- **WHEN** `wip_limit` is 2, `require_approval = false`, one ticket carries `awaiting-review`, tickets `u` and `v` carry `ready-to-merge`, a merge job names `u` in `merging`, and a new ticket is ready
- **THEN** the dispatcher does not start it and logs `new work waits: 1 in review, 1 queued for merge (+1 merging, not counted), 0 new running, wip_limit 2`

#### Scenario: Human wait counts
- **WHEN** `wip_limit` is 2, `require_approval = true`, two tickets carry `ready-to-merge` and wait for `orch approve`, and a new ticket is ready
- **THEN** the dispatcher does not start it and logs `new work waits: 0 in review, 2 queued for merge, 0 new running, wip_limit 2`

#### Scenario: Merge job ended
- **WHEN** the merge job that named `t` in `merging` ends and `t` still carries `ready-to-merge`
- **THEN** `t` counts toward the WIP limit again at the next pass
