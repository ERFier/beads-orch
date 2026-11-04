## MODIFIED Requirements

### Requirement: Limit on unfinished work
The dispatcher SHALL start a stage-4 ticket that is not expedited only while the WIP count is below `[general] wip_limit`. The WIP count is the tickets that carry `awaiting-review` or `ready-to-merge` across all repos, plus the running new work (REQ-548). Each start in a pass SHALL raise the count by one. Stages 1 to 3 and expedited tickets SHALL still run. `wip_limit` SHALL default to 2, and `0` SHALL disable the limit. A hold SHALL be logged once per change of the counted set.

#### Scenario: New work waits for reviews
- **WHEN** `wip_limit` is 2, three tickets carry `awaiting-review`, and the only ready ticket is a new implementation ticket
- **THEN** the dispatcher starts no ticket in that pass and logs `new work waits: 3 in review or merge, 0 new running, wip_limit 2`

#### Scenario: Limit reached by waiting tickets
- **WHEN** `wip_limit` is 2, two tickets carry `awaiting-review`, no new work runs, and a new implementation ticket is ready
- **THEN** the dispatcher does not start it

#### Scenario: Burst after a merge
- **WHEN** `wip_limit` is 2 and `max_parallel` is 4, one ticket carries `ready-to-merge`, no new work runs, and three new tickets are ready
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

### Requirement: Running new work is recorded and counted
When a ticket job starts a ticket whose dispatch stage is 4, orch SHALL write `"new": true` into that job's `runs` entry, and SHALL write no `new` field for any other start. Running new work SHALL be the `runs` entries with `new` set to `true` whose ticket carries neither `awaiting-review` nor `ready-to-merge`. An entry without `new`, or with a non-bool `new`, SHALL count as not new. Expedited stage-4 starts SHALL be marked too. (REQ-548)

#### Scenario: New ticket starts
- **WHEN** the scheduler starts a ready ticket of stage 4
- **THEN** its `runs` entry has `"new": true` until the job ends

#### Scenario: Review and answer are not new
- **WHEN** the scheduler starts a review ticket, an answer ticket or a sent-back ticket
- **THEN** its `runs` entry has no `new` field

#### Scenario: Counted once
- **WHEN** a ticket's job with `"new": true` still runs and the ticket already carries `awaiting-review`
- **THEN** the WIP count counts that ticket once, as waiting

#### Scenario: Older state
- **WHEN** `state.json` holds a ticket job's `runs` entry without `new`
- **THEN** the state loads and that job does not count as new work

#### Scenario: Expedited new work counts
- **WHEN** `wip_limit` is 2, an expedited stage-4 ticket runs, one ticket carries `awaiting-review`, and a new ticket outside the expedited tree is ready
- **THEN** the dispatcher does not start the new ticket
