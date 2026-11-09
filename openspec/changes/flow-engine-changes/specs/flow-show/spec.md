## RENAMED Requirements

- FROM: `### Requirement: Today's flow is defined as data at four levels`
- TO: `### Requirement: Today's flow is defined as data at five levels`

## MODIFIED Requirements

### Requirement: Today's flow is defined as data at five levels
orch SHALL hold a built-in definition of its flow at the levels `pipeline` (a repo's configured steps), `change` (proposal, plan, tickets, replan, archive, change merge), `ticket` (dispatch, implement, post-run checks, attempt gate, review, approval, merge and their loops), `review` (the review unit) and `archive` (the archive unit). The flow engine SHALL run the ticket, review, change and archive levels (REQ-663, REQ-688). (REQ-399)

#### Scenario: Ticket level
- **WHEN** the ticket level is built with default configuration
- **THEN** it has the nodes `dispatch`, `implement`, `post-run-checks`, `attempt-gate`, `review`, `approval` and `merge`, and the edge `attempt-gate → implement` carries the bound `general.max_attempts` with value 2

#### Scenario: Bound values from the repo
- **WHEN** `orch.toml` sets `[general] max_review_rounds = 4`
- **THEN** the bound of the edge `review → implement` for `changes_requested` has value 4 and default 2

#### Scenario: Change level links to the ticket level
- **WHEN** the change level is built
- **THEN** its node `tickets` has the sub-level `ticket`

#### Scenario: Ticket level links to the review level
- **WHEN** the ticket level is built
- **THEN** its node `review` has the sub-level `review`, whose nodes include `start`, `run`, `needs-human`, `approved`, `changes-requested` and `closed`

#### Scenario: Change level links to the archive level
- **WHEN** the change level is built
- **THEN** its node `archive` has the sub-level `archive`, whose nodes include `start`, `run`, `merge`, `needs-human`, `archived` and `closed`, and the change level has no node `decisions`

#### Scenario: Change merge moves the base
- **WHEN** the change level is built
- **THEN** its edge `change-merge>done:into base` moves `base` and carries the guards base check, merge gate, approval and merge into

#### Scenario: Only the shadow reads the definition at run time
- **WHEN** the source of `src/beads_orch` is scanned for imports of `flowdef`
- **THEN** the only importers are `cli`, `graph`, `app/ticketflow` and `app/changeflow`, and the engine's machines are built from `flowdef` only in `app/ticketflow`

### Requirement: The flow definition stays in step with the code
`flowdef.drift()` SHALL return one line per mismatch between definition and code outside the levels the engine runs: a built-in step kind without a pipeline template or a template naming no built-in step kind, a step-template, bound or guard code reference that does not resolve, a bound the bundled `orch.toml` template does not show, a bound default that differs from the template. The test suite SHALL assert it returns nothing. (REQ-400)

#### Scenario: In step
- **WHEN** `flowdef.drift()` runs on the shipped code
- **THEN** it returns an empty list

#### Scenario: New built-in step kind
- **WHEN** a built-in step kind `deploy` is registered and the definition has no template for it
- **THEN** `drift()` returns a line naming `deploy`

#### Scenario: Renamed bound key
- **WHEN** a bound names the key `general.max_retries`, which the bundled `orch.toml` template does not show
- **THEN** `drift()` returns a line naming `max_retries`

#### Scenario: Missing function
- **WHEN** a step template's code reference is `pipeline.no_such_function`
- **THEN** `drift()` returns a line naming `pipeline.no_such_function`

#### Scenario: Engine-run levels are not checked here
- **WHEN** a ticket-level or change-level node's code reference does not resolve
- **THEN** `drift()` returns no line for it, and the engine's effect-table test fails instead

### Requirement: One versioned graph document for flow and instances
orch SHALL describe the flow as one JSON document with `"schema": "orch-flow"` and `"v": 1`: levels with nodes (id, type, actor, label, code, sub-level), edges (id, from, to, label, condition, guards, moves, bound), bounds (key, value, default) and guards, plus an instance layer `instances` and `relations`. `orch flow show` SHALL emit the instance layer empty; `orch graph` SHALL fill it. Adding keys or values SHALL keep `v`. (REQ-401)

#### Scenario: JSON document
- **WHEN** `orch flow show --format json` runs
- **THEN** stdout is one JSON object with `schema` `orch-flow`, `v` 1, the repo, five levels, and empty `instances` and `relations`

#### Scenario: Enumerations
- **WHEN** the document is built
- **THEN** every node type is one of `start`, `end`, `task`, `gate`, `wait`, every actor one of `orch`, `agent`, `human`, and every `moves` one of `null`, `base`, `integration`, `release`

#### Scenario: Filled instance layer
- **WHEN** `orch graph --format json` runs in a workspace with open tickets
- **THEN** stdout is one JSON object with `schema` `orch-flow`, `v` 1, the same levels as `orch flow show --format json` for the system repo, and non-empty `instances`

### Requirement: orch flow show prints the flow in five formats
`orch flow show [--repo DB] [--level pipeline|change|ticket|review|archive] [--format text|mermaid|dot|bpmn|json]` SHALL print the flow of one repo (default: the system repo), every level in the order pipeline, change, ticket, review, archive unless `--level` names one, in `text` unless `--format` names another. An unknown repo SHALL exit 2 naming it; a document that fails validation SHALL print the problems on stderr and exit 1. (REQ-405)

#### Scenario: Default text
- **WHEN** the user runs `orch flow show`
- **THEN** the output has the headings `pipeline (<system repo>)`, `change (<system repo>)`, `ticket (<system repo>)`, `review (<system repo>)` and `archive (<system repo>)` in that order, and exit code 0

#### Scenario: Mermaid of one level
- **WHEN** the user runs `orch flow show --level ticket --format mermaid`
- **THEN** stdout starts with `flowchart LR` and has one subgraph, `ticket`

#### Scenario: DOT
- **WHEN** the user runs `orch flow show --format dot`
- **THEN** stdout is one `digraph orch_flow` with one cluster per level

#### Scenario: Unknown repo
- **WHEN** the user runs `orch flow show --repo nope`
- **THEN** the command exits 2 and stderr names `nope`
