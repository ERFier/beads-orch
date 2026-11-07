## MODIFIED Requirements

### Requirement: A waiting start is logged once per reason
A start that waits for a limit or for admission SHALL log one line naming the ticket or target, what waits and the reason, and SHALL log again only when its reason changes. orch SHALL serve waiting starts in the order they began to wait, except that a waiting release gate goes first (REQ-673) and holds other gates while it waits for gate room (REQ-674).

#### Scenario: Gate waits for memory
- **WHEN** ticket B's attempt gate waits for memory over three checks
- **THEN** the log has one line for B naming the attempt gate and the needed and free memory

#### Scenario: Gate held for a release
- **WHEN** ticket C's merge gate waits over three checks while the release gate of its repo waits with `max_gates 2 reached`
- **THEN** the log has one line `C: merge gate waits: waiting for release gate`
