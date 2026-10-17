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
The dispatcher SHALL NOT start a stage-4 ticket while more tickets than `[general] wip_limit` carry `awaiting-review` or `ready-to-merge` across all repos. It SHALL still run tickets of stages 1 to 3 and expedited tickets. `wip_limit` SHALL default to 2 when absent, and `0` SHALL disable the limit. When the limit holds back work, the dispatcher SHALL log it once per change of the waiting set, not on every poll.

#### Scenario: New work waits for reviews
- **WHEN** `wip_limit` is 2, three tickets carry `awaiting-review`, and the only ready ticket is a new implementation ticket
- **THEN** the dispatcher starts no ticket in that pass and logs that new work waits for 3 tickets in review or merge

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
