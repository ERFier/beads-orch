## MODIFIED Requirements

### Requirement: Send-backs are limited per ticket
orch SHALL count every send-back of a ticket to its implementer that is not a base conflict, which is a failed or timed-out merge gate. When the count has reached `[general] max_sendbacks` (default 3), orch SHALL label the ticket `needs-human`, keep the last finding, and not send it back again. A base conflict SHALL NOT change this count. A replan or an escalation SHALL NOT reset the count.

#### Scenario: Merge gate times out every time
- **WHEN** a ticket's merge gate times out on every merge with the default limit
- **THEN** after the third send-back the ticket is labeled `needs-human` instead of being sent back a fourth time

#### Scenario: A base conflict leaves the gate count alone
- **WHEN** a ticket with `sendbacks` 1 is sent back because merging `develop` into its branch conflicts after the run
- **THEN** its `sendbacks` stays 1

## ADDED Requirements

### Requirement: Base-conflict send-backs have their own limit
orch SHALL count a send-back caused by a conflict of the base merge into the ticket branch (after the run, before the review, or in the merge's base sync) as `conflict_sendbacks`. At `[general] max_conflict_sendbacks` (default 3) it SHALL hold the ticket at `needs-human` with `conflict send-back limit reached: <finding>`. A value that is not a positive integer SHALL be rejected at load. `orch status` SHALL show both counters. (REQ-681)

#### Scenario: Conflicts and red gates in turn
- **WHEN** a ticket with the default limits is sent back for a conflict, a red merge gate, a conflict and a red merge gate
- **THEN** it is sent back all four times, with `conflict_sendbacks` 2 and `sendbacks` 2, and is not labelled `needs-human`

#### Scenario: Conflict budget used up
- **WHEN** a ticket with `conflict_sendbacks` 3 and the default limit conflicts with its base before the review
- **THEN** it is labelled `needs-human` with `conflict send-back limit reached:` and is not sent back

#### Scenario: Existing config without the key
- **WHEN** `orch.toml` has no `max_conflict_sendbacks`
- **THEN** orch behaves as with `max_conflict_sendbacks = 3`

#### Scenario: Invalid value
- **WHEN** `max_conflict_sendbacks = 0`
- **THEN** every `orch` command that loads the config exits non-zero naming `max_conflict_sendbacks`

#### Scenario: Status shows both counters
- **WHEN** a held ticket has `sendbacks` 1 and `conflict_sendbacks` 2
- **THEN** the read model row for the ticket carries both counters with these values

### Requirement: A human release renews a used-up send-back budget
When a human releases a ticket held at `needs-human`, orch SHALL set `sendbacks` to 0 if it has reached `max_sendbacks`, and `conflict_sendbacks` to 0 if it has reached `max_conflict_sendbacks`. A counter below its limit and every other counter SHALL keep its value. A replan or an escalation SHALL NOT reset either counter. (REQ-683)

#### Scenario: Conflict budget renewed
- **WHEN** a ticket held with `conflict_sendbacks` 3 and `sendbacks` 1 is released by removing `needs-human`
- **THEN** its record has `conflict_sendbacks` 0 and `sendbacks` 1, and its next base conflict sends it back to the implementer

#### Scenario: Attempts are not renewed
- **WHEN** a ticket held with `attempts` 2 and `sendbacks` 3 is released
- **THEN** its record has `sendbacks` 0 and `attempts` 2
