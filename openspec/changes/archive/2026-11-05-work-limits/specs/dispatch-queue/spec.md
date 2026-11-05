## MODIFIED Requirements

### Requirement: The WIP-limit reason names the count
In `orch queue --all`, the reason of a ticket held by the WIP limit SHALL name the tickets in review, the tickets queued for merge, the tickets being merged when there are any (REQ-576), the running new work (REQ-548) and `wip_limit`, as in `1 in review, 0 queued for merge, 1 new running, wip_limit 2`. `--json` SHALL keep the reason code `wip` with that text as its detail. The count SHALL be the one the loop uses. (REQ-549)

#### Scenario: Held by running new work
- **WHEN** `wip_limit` is 2, one ticket carries `awaiting-review`, one new ticket runs in `orch run`, and `app-4` is a ready new ticket
- **THEN** `orch queue --all` lists `app-4` with `1 in review, 0 queued for merge, 1 new running, wip_limit 2`

#### Scenario: Same count as the loop
- **WHEN** the same open tickets and `runs` entries are given to `orch queue` and to the loop's dispatch
- **THEN** `orch queue` holds a new ticket exactly when the loop does not start it

#### Scenario: Merging ticket named apart
- **WHEN** `wip_limit` is 2, two tickets carry `awaiting-review`, ticket `t` carries `ready-to-merge` and a merge job names it in `merging`, and `app-4` is a ready new ticket
- **THEN** `orch queue --all` lists `app-4` with `2 in review, 0 queued for merge (+1 merging, not counted), 0 new running, wip_limit 2`
