## ADDED Requirements

### Requirement: Change ticket tree checks are shown at the lowest tier
The finding text, the 20-id cap and the attempt count of a plan with tickets outside its change ticket SHALL be tested in process against `kinds._spec_gap` and `specs.outside_tree`. `tests/e2e` SHALL keep one flow that sends such a plan back and passes it on the next attempt, and one flow for a record of an earlier version. Every REQ id and every `ticket-tree` scenario SHALL keep at least one test.

#### Scenario: Outside tickets in one flow
- **WHEN** the e2e flow plans a change whose planner first creates its own epic, then closes it and plans below the change ticket
- **THEN** the first attempt is sent back with a finding naming the change ticket and the outside ids, and the second attempt passes with the change ticket as the record's epic

#### Scenario: Finding and attempts in process
- **WHEN** the unit test calls `kinds._spec_gap` with 25 outside ids, first at attempt 0 and then at attempt 1 with `max_attempts` 2
- **THEN** the finding names 20 ids and `… and 5 more`, the first call sets the ticket open without `needs-human`, and the second calls `needs-human` with the outside-tree reason

#### Scenario: E2e count of the change ticket tree
- **WHEN** `tests/e2e` is collected after this change
- **THEN** it holds two of the five e2e tests that `change-ticket-tree` added, and `pytest --req-report` lists every REQ id it listed before
