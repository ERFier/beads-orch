## MODIFIED Requirements

### Requirement: orch queue shows why tickets wait
With `--all`, `orch queue` SHALL also list each open ticket with a role of the repo's level that it does not start now, with the first reason that applies: hold label, not open, program missing, single intake (REQ-764), an admission refusal (drain, provider paused, change slot), open sub-tickets, change held, target red, WIP limit, in progress, waiting for an answer, blocked by open tickets, or not ready in Beads. `--json` SHALL print it as a document with `"v": 1` and a reason code per ticket.

#### Scenario: Blocked ticket
- **WHEN** `app-7` has the role `worker` and is blocked by the open ticket `app-6`
- **THEN** `orch queue --all` lists `app-7 worker: blocked by app-6`

#### Scenario: Waiting for an answer
- **WHEN** `app-8` is blocked by the open question `app-20` for the human
- **THEN** `orch queue --all` lists `app-8` with `waiting for an answer app-20 (human)`

#### Scenario: Change held
- **WHEN** `app-9` belongs to a change held by a base conflict
- **THEN** `orch queue --all` lists `app-9` with `change held` and the hold reason

#### Scenario: Provider paused
- **WHEN** every tool of `app-10`'s role belongs to a paused provider
- **THEN** `orch queue --all` lists `app-10` with `provider paused` and the provider with its end, and `--json` gives the reason `provider-paused`

#### Scenario: Drain
- **WHEN** a drain is set and `app-11` is a ready new ticket in no started change
- **THEN** `orch queue --all` lists `app-11` with `drain`, and `--json` gives the reason `drain`

#### Scenario: Change slot before the ticket's own blocks
- **WHEN** `app-12` is a member of a bug batch that waits for a change slot and also has an open sub-ticket
- **THEN** `orch queue --all` lists `app-12` with `change-slot`

#### Scenario: Top-level bug in a single-intake repo
- **WHEN** repo `app` has single intake and bug `app-13` with `role:worker` and no parent is ready
- **THEN** `orch queue --all` lists `app-13` with `single intake: enters as a candidate or bug`, and `--json` gives the reason `intake`
