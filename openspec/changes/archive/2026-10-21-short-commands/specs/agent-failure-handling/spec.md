## MODIFIED Requirements

### Requirement: A human can end a pause early
`orch unpause <provider>` SHALL end that provider's pause of any class, manual included, and `orch unpause` without an argument SHALL end all provider pauses and the dispatch hold of `orch pause --all`. It SHALL print each pause it ended with its class and who set a manual one, and exit 0 when nothing was paused. It SHALL be refused inside an agent run like the other dispatcher commands, and it SHALL NOT lose concurrent state changes of a running loop.

#### Scenario: Unpause while orch runs
- **WHEN** a human runs `orch unpause anthropic` while the loop waits for that provider
- **THEN** the loop dispatches `anthropic` tickets on its next pass

#### Scenario: Unpause ends a manual pause and the hold
- **WHEN** `anthropic` is paused by `orch pause anthropic`, dispatching is held by `orch pause --all`, and a human runs `orch unpause`
- **THEN** the command prints both as ended and the next pass dispatches again
