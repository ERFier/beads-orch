## ADDED Requirements

### Requirement: The ranking ticket is never held by the WIP limit
REQ-553: The dispatcher SHALL start a ready ticket whose role has kind `rank` while the WIP limit holds new work, as it does for review and answer tickets, and SHALL NOT count it as new work. Its stage and priority SHALL keep their place in the order.

#### Scenario: Ranking ticket while new work is held
- **WHEN** `wip_limit = 2`, three tickets carry `awaiting-review`, and the ready tickets are a ranking ticket and a new implementation ticket
- **THEN** the dispatcher starts the ranking ticket and not the implementation ticket

#### Scenario: Ranking ticket does not count
- **WHEN** `wip_limit = 2`, one ticket carries `awaiting-review`, a ranking ticket is running, and a new implementation ticket is ready
- **THEN** the WIP count is 1 and the dispatcher starts the implementation ticket
