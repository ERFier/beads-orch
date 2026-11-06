## MODIFIED Requirements

### Requirement: One waiting rule
REQ-616: The read model SHALL give each open ticket with a role of its repo's level that is not in the dispatch order one waiting reason. The reason SHALL be the first that applies, in this order: dispatch filter skip (the admission refusal of drain, provider pause or change slot before the ticket's own blocks), running ancestor, WIP limit, in progress, waiting for an answer, blocked by open tickets, not ready in Beads. The codes and details SHALL be those `orch queue --all` and `--json` print.

#### Scenario: Skip reason first
- **WHEN** `app-9` belongs to a change held by a base conflict and is also blocked by `app-6`
- **THEN** its waiting reason is `change-held`

#### Scenario: WIP detail
- **WHEN** `wip_limit` is 2, one ticket carries `awaiting-review`, one new ticket runs, and `app-4` is a ready new ticket
- **THEN** the waiting reason of `app-4` is `wip` with the detail `1 in review, 0 queued for merge, 1 new running, wip_limit 2`

#### Scenario: Drain detail
- **WHEN** a drain is set and `app-4` is a ready new ticket in no started change
- **THEN** the waiting reason of `app-4` is `drain`
