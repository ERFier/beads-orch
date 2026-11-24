## ADDED Requirements

### Requirement: A review limit stop lists the blocking findings
When review rounds are used up and the ticket or change goes to `needs-human` or to its triage question, the stop reason SHALL end with `; blocking: ` and, for at most 20 blocking findings of the last round, their id, category, severity and file, followed by the omitted count when there are more. Finding text SHALL NOT be part of the reason. (REQ-780)

#### Scenario: Ticket at the round limit
- **WHEN** ticket `t-1` uses up its review rounds and the last round blocked on `F1` `correctness/major` at `src/a.py:3` and `F3` `test-coverage/major` at `tests/unit/test_a.py`
- **THEN** its `needs-human` note ends with `blocking: F1 correctness/major src/a.py:3, F3 test-coverage/major tests/unit/test_a.py`

#### Scenario: More than 20 blocking findings
- **WHEN** the last round blocked on 23 findings
- **THEN** the reason names 20 of them and `and 3 more`
