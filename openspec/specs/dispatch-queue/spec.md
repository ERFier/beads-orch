# dispatch-queue Specification

## Purpose
TBD - created by archiving change runtime-visibility. Update Purpose after archive.

## Requirements

### Requirement: orch queue shows the dispatch order
`orch queue [--repo DB] [--json]` SHALL print, per repo, the tickets `orch run` would start next in its dispatch order, each with role, the tool orch would choose, and the reasons for its position (expedite mark, stage, position in `bd ready`). It SHALL use the loop's own selection code, write no state, take no lock `orch run` needs, and work while `orch run` runs. A dispatch pause or schedule hold SHALL be shown as a header.

#### Scenario: Expedited ticket first
- **WHEN** `app-3` and `app-5` are ready new tickets and change `x` holding `app-5` is expedited
- **THEN** `orch queue` lists `1. app-5` with `expedited x` before `2. app-3`

#### Scenario: Same order as the loop
- **WHEN** a set of ready tickets is given to `orch queue` and to the loop's dispatch one ticket at a time
- **THEN** the order `orch queue` prints equals the order in which the loop picks the tickets

#### Scenario: Dispatch paused
- **WHEN** the dispatch is paused by `alice` until 18:00
- **THEN** `orch queue` prints `dispatch paused by alice until 18:00: nothing starts` before the order

#### Scenario: Read-only while orch run runs
- **WHEN** `orch run` holds its lock and `orch queue` runs
- **THEN** `orch queue` exits 0 and `state.json` is byte-identical afterwards

### Requirement: orch queue shows why tickets wait
With `--all`, `orch queue` SHALL also list each open ticket with a role of the repo's level that it does not start now, with the first reason that applies: hold label, not open, provider paused, open sub-tickets, change held, WIP limit, in progress, waiting for an answer, blocked by open tickets, or not ready in Beads. `--json` SHALL print the same as a document with `"v": 1` and a reason code per ticket.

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
