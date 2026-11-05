# dispatch-order Specification

## Purpose
Defines the order in which the dispatcher picks the next ticket among the ready tickets it may run: in-flight work before new work, a limit on unfinished work, and expedited ticket trees ahead of everything.

## Requirements

### Requirement: Dispatch by stage, then priority
Among the ready tickets it may run in a pass, the dispatcher SHALL pick from the lowest stage:
1. review tickets (role kind `review`);
2. work tickets that have run (an attempt, review round or send-back is recorded);
3. tickets in a tree (epic or planned change) with another started ticket that is not closed;
4. all other tickets.

Within a stage, it SHALL keep the `bd ready` order (priority, then age).

#### Scenario: A review goes before older new work
- **WHEN** an older P1 implementation ticket that never ran and a newer P1 review ticket are both ready
- **THEN** the dispatcher runs the review ticket first

#### Scenario: Rework goes before new work
- **WHEN** a P2 ticket that a review sent back and a P1 ticket that never ran are both ready, and neither belongs to an in-flight tree
- **THEN** the dispatcher runs the sent-back P2 ticket first

#### Scenario: In-flight change before a new one
- **WHEN** a ticket of a change whose other ticket is in review and a ticket of a change where nothing has run are both ready, with the same priority and stage otherwise
- **THEN** the dispatcher runs the ticket of the in-flight change first

#### Scenario: Priority inside a stage
- **WHEN** two review tickets with priorities P1 and P2 are ready
- **THEN** the dispatcher runs the P1 review first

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

### Requirement: Expedite command
`orch expedite <ticket>` and `orch expedite --change <name>` SHALL mark an expedited root, and `orch unexpedite` with the same argument SHALL remove the mark. Marks SHALL be stored in orch's state in marking order and SHALL NOT change any ticket in Beads. A mark SHALL be removed automatically when its root ticket is closed or its change is archived.

#### Scenario: Unknown target
- **WHEN** the user runs `orch expedite` with a ticket id or change name that does not exist
- **THEN** the command exits non-zero with a message and stores nothing

#### Scenario: Root finished
- **WHEN** an expedited root ticket is closed, or its change is archived
- **THEN** the mark is removed and `orch status` no longer lists it

### Requirement: Expedited tickets go first
A ready ticket inside an expedited tree SHALL go before every ticket outside such trees, regardless of stage, priority or the WIP limit. A tree is the root, its descendants by parent, and for a change the tickets recorded for its plan, including tickets created after the mark. The root marked first SHALL go first; inside a tree, the stage order applies. When no expedited ticket is ready, the dispatcher SHALL pick as if nothing were expedited.

#### Scenario: Expedited change ahead of a P0 ticket
- **WHEN** change `x` is expedited, one of its P3 tickets is ready, and an unrelated P0 ticket is ready
- **THEN** the dispatcher runs the P3 ticket of `x` first

#### Scenario: Later tickets of an expedited change
- **WHEN** change `x` is expedited and its plan run later creates new tickets
- **THEN** those tickets are expedited too

#### Scenario: Expedite reorders only
- **WHEN** ticket `t` is expedited but blocked, and another ticket is ready
- **THEN** the dispatcher runs the other ticket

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

### Requirement: The ranking ticket is never held by the WIP limit
REQ-553: The dispatcher SHALL start a ready ticket whose role has kind `rank` while the WIP limit holds new work, as it does for review and answer tickets, and SHALL NOT count it as new work. Its stage and priority SHALL keep their place in the order.

#### Scenario: Ranking ticket while new work is held
- **WHEN** `wip_limit = 2`, three tickets carry `awaiting-review`, and the ready tickets are a ranking ticket and a new implementation ticket
- **THEN** the dispatcher starts the ranking ticket and not the implementation ticket

#### Scenario: Ranking ticket does not count
- **WHEN** `wip_limit = 2`, one ticket carries `awaiting-review`, a ranking ticket is running, and a new implementation ticket is ready
- **THEN** the WIP count is 1 and the dispatcher starts the implementation ticket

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
