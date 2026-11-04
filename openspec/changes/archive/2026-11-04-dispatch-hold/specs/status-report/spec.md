## MODIFIED Requirements

### Requirement: Stage counts and ages
`orch status` SHALL print the number of ready tickets per dispatch stage (review, rework, in-flight, new) and, for each non-empty stage, the age of its oldest ticket since that ticket last changed status. It SHALL also print the WIP count of the loop: the tickets in review or merge, the running new work (REQ-548), the configured `wip_limit`, and whether the limit currently holds back new work.

#### Scenario: Pipeline summary
- **WHEN** two reviews and three new tickets are ready, and three tickets carry `awaiting-review` with `wip_limit = 2`
- **THEN** `orch status` shows 2 in the review stage, 3 in the new stage, each with the age of its oldest ticket, and `in review or merge 3, new running 0, limit 2: new work held`

#### Scenario: Held by running new work
- **WHEN** one ticket carries `ready-to-merge`, one new ticket runs, and `wip_limit = 2`
- **THEN** `orch status` shows `in review or merge 1, new running 1, limit 2: new work held`

### Requirement: Expedited roots are shown
`orch status` SHALL list every expedited root in the order it goes first, with the number of its open tickets. When at least one root is listed, it SHALL add that expedite only reorders and does not stop other work.

#### Scenario: One expedited change
- **WHEN** change `x` is expedited and has four open tickets
- **THEN** `orch status` shows `Expedited: x (4 open)` and `expedite reorders only; other work still starts`

#### Scenario: No marks
- **WHEN** no root is expedited
- **THEN** `orch status` shows no expedite line
