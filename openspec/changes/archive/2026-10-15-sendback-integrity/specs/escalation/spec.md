## ADDED Requirements

### Requirement: Send-backs are limited per ticket
orch SHALL count every send-back of a ticket to its implementer: a base conflict found before a review or the merge gate, and a failed or timed-out merge gate. When the count has reached `[general] max_sendbacks` (default 3), orch SHALL label the ticket `needs-human`, keep the last finding, and not send it back again. A replan or an escalation SHALL NOT reset the count.

#### Scenario: Merge gate times out every time
- **WHEN** a ticket's merge gate times out on every merge with the default limit
- **THEN** after the third send-back the ticket is labeled `needs-human` instead of being sent back a fourth time

### Requirement: The send-back limit is configured safely
An `orch.toml` without `[general] max_sendbacks` SHALL behave as with `max_sendbacks = 3`. A value that is not a positive integer SHALL be rejected at config load, naming the key.

#### Scenario: Invalid value
- **WHEN** `max_sendbacks = 0`
- **THEN** every `orch` command that loads the config exits non-zero naming `max_sendbacks`

#### Scenario: Existing config without the key
- **WHEN** `orch.toml` has no `max_sendbacks`
- **THEN** orch behaves as with `max_sendbacks = 3`

### Requirement: A run that changes nothing after a send-back is a failed attempt
After a send-back, orch SHALL remember the tree of the ticket branch and the base commit it was sent back with. When the implementer's next run leaves the same tree and the base branch has not moved, orch SHALL count a failed attempt with the reason "no change after send-back". It SHALL NOT reuse an earlier gate result for that tree and SHALL NOT create a review.

#### Scenario: Implementer changes nothing
- **WHEN** a ticket was sent back after a failed merge gate and the implementer's run leaves the branch unchanged while `develop` stays the same
- **THEN** a failed attempt "no change after send-back" is counted, and no gate and no review run

#### Scenario: Base moved
- **WHEN** the implementer's run changes nothing but `develop` has moved since the send-back
- **THEN** orch merges the base and continues with the gate as usual
