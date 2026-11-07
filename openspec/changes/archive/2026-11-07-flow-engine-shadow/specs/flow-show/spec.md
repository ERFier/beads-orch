## MODIFIED Requirements

### Requirement: Today's flow is defined as data at three levels
orch SHALL hold a built-in definition of today's flow at the levels `pipeline` (a repo's configured steps), `change` (proposal, plan, decision tickets, tickets, replan, archive, change merge) and `ticket` (dispatch, implement, post-run checks, attempt gate, review, approval, merge, and the attempt, replan, review-round and send-back loops). While the flow runs, only the shadow flow engine (REQ-649) SHALL read it, and it SHALL decide nothing. (REQ-399)

#### Scenario: Ticket level
- **WHEN** the ticket level is built with default configuration
- **THEN** it has the nodes `dispatch`, `implement`, `post-run-checks`, `attempt-gate`, `review`, `approval` and `merge`, and the edge `attempt-gate → implement` carries the bound `general.max_attempts` with value 2

#### Scenario: Bound values from the repo
- **WHEN** `orch.toml` sets `[general] max_review_rounds = 4`
- **THEN** the bound of the edge `review → implement` for `changes_requested` has value 4 and default 2

#### Scenario: Change level links to the ticket level
- **WHEN** the change level is built
- **THEN** its node `tickets` has the sub-level `ticket`

#### Scenario: Only the shadow reads the definition at run time
- **WHEN** the source of `src/beads_orch` is scanned for imports of `flowdef`
- **THEN** the only importers are `cli`, `graph` and `app/flowshadow`, and no value returned by `app.flowshadow` is used by its callers
