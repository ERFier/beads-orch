## ADDED Requirements

### Requirement: orch expedite can flag the release
REQ-772: `orch expedite --release <ticket>` SHALL set the expedite mark and the metadata `release_after_merge` on the ticket, under the rules and refusals of `orch release after` (REQ-514), and print both. When the flag is refused, no mark SHALL be stored and the command SHALL exit non-zero naming the reason. `--release` SHALL be refused with `--change`.

#### Scenario: Expedited bug released after its merge
- **WHEN** the user runs `orch expedite --release app-9` on an open bug of a repo with a release pipeline
- **THEN** `app-9` is expedited and has `release_after_merge` = `true`, and after the change that takes it merges a release run starts and names it

#### Scenario: No release pipeline
- **WHEN** the repo of `app-9` has no release pipeline
- **THEN** the command exits non-zero naming the missing release pipeline, and no mark is stored

#### Scenario: Change mark
- **WHEN** the user runs `orch expedite --release --change x`
- **THEN** the command exits non-zero and stores nothing

## MODIFIED Requirements

### Requirement: Limit on unfinished work
The dispatcher SHALL start a stage-4 ticket only while the WIP count is below `[general] wip_limit`. The WIP count is the tickets with `awaiting-review` or `ready-to-merge` in all repos, except those being merged (REQ-576), plus the running new work (REQ-548). Each start in a pass SHALL add one. Stages 1 to 3 SHALL still run; an expedited stage-4 ticket SHALL wait and start first. `wip_limit` SHALL default to 2; `0` disables the limit. A hold SHALL be logged once per change of the counted set.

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

#### Scenario: Expedited new work waits only for WIP
- **WHEN** `wip_limit` is 2, two tickets carry `awaiting-review`, and an expedited new ticket and a P0 new ticket are ready
- **THEN** the dispatcher starts neither, and when one review ends it starts the expedited ticket first

### Requirement: Expedited tickets go first
A ready ticket inside an expedited tree SHALL go before every ticket outside such trees, regardless of stage or priority; a stage-4 one SHALL still wait for the WIP limit. A tree is the root, its descendants by parent, and for a change the tickets recorded for its plan, including tickets created after the mark. The root marked first SHALL go first; inside a tree, the stage order applies. When no expedited ticket is ready, the dispatcher SHALL pick as if nothing were expedited.

#### Scenario: Expedited change ahead of a P0 ticket
- **WHEN** change `x` is expedited, one of its P3 tickets is ready, the WIP count is below the limit, and an unrelated P0 ticket is ready
- **THEN** the dispatcher runs the P3 ticket of `x` first

#### Scenario: Later tickets of an expedited change
- **WHEN** change `x` is expedited and its plan run later creates new tickets
- **THEN** those tickets are expedited too

#### Scenario: Expedite reorders only
- **WHEN** ticket `t` is expedited but blocked, and another ticket is ready
- **THEN** the dispatcher runs the other ticket
