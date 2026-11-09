# flow-show Specification

## Purpose
TBD - created by archiving change flow-show. Update Purpose after archive.

## Requirements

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

### Requirement: Flow graphs are validated
`flowdef.validate(doc)` SHALL return one line per problem: per level exactly one start node and at least one end node; every node reachable from the start; an end reachable from every node; every cycle passing a bounded edge or a node with actor `human`; every edge that moves a branch carrying the guards its target needs (`base`: base-check, merge-gate, approval, merge-into; `integration`: base-check, merge-gate, merge-into; `release`: release-gate, merge-into). (REQ-402)

#### Scenario: Built-in flow is valid
- **WHEN** the document is built for a repo with default configuration and for one with every pipeline step kind
- **THEN** `validate` returns an empty list

#### Scenario: Unbounded loop
- **WHEN** the bound is removed from the edge `attempt-gate → implement`
- **THEN** `validate` returns a line naming the cycle through `attempt-gate` and `implement`

#### Scenario: Unguarded branch move
- **WHEN** the edge `merge → merged` labelled `into base` lacks the guard `approval`
- **THEN** `validate` returns a line naming the edge and `approval`

#### Scenario: Dead end
- **WHEN** a level has a node with no path to an end node
- **THEN** `validate` returns a line naming that node

### Requirement: Instance nodes link to flow steps
Every instance in the document SHALL name its step as `<level>:<node>`, and `flowdef.validate` SHALL reject an instance whose step names no node of that level, an instance kind outside `ticket`, `change`, `review`, `question`, `work-package`, and a relation naming an unknown instance. (REQ-403)

#### Scenario: Valid link
- **WHEN** a document has the instance `{"id": "x-1", "kind": "ticket", "step": "ticket:review", ...}`
- **THEN** `validate` returns no line for it

#### Scenario: Unknown step
- **WHEN** an instance names the step `ticket:deploy`
- **THEN** `validate` returns a line naming the instance and `ticket:deploy`

#### Scenario: Unknown relation end
- **WHEN** a relation names the instance `x-9`, which the document does not hold
- **THEN** `validate` returns a line naming `x-9`

### Requirement: The pipeline level follows the repo's configured steps
The pipeline level of a repo SHALL have one node per configured step, in order, each with a `done` edge to the next, a `fail` edge to a human hold node that returns by `resume` to the step and continues by `skip`. The `release` step's `done` edge SHALL move `release`. A plugin or unknown step SHALL be a plain node. A repo without a pipeline table SHALL show start to end only. (REQ-404)

#### Scenario: Configured order
- **WHEN** the repo's steps are `close-candidates`, `propose`, `plan`
- **THEN** the level's nodes between start and end are `1-close-candidates`, `2-propose`, `3-plan` in that order, and `2-propose` and `3-plan` have the sub-level `change`

#### Scenario: Hold and resume
- **WHEN** the pipeline level is built for any step
- **THEN** the step has a `fail` edge to `hold-<n>`, whose actor is `human`, with a `resume` edge back and a `skip` edge to the next node

#### Scenario: Plugin step
- **WHEN** a step resolves to a plugin step kind `deploy`
- **THEN** it appears as a task node with actor `orch` and no code reference, and the document still validates

#### Scenario: No pipeline table
- **WHEN** the repo has no `[repos.<db>.pipeline]` table
- **THEN** the pipeline level has only the start and end node and an edge between them naming the missing table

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

### Requirement: BPMN output carries a built-in layout
`--format bpmn` SHALL print BPMN 2.0 XML with one pool and one non-executable process per level and diagram data (a shape per pool and node, waypoints per flow) from a layered layout in the standard library. Equal documents SHALL give equal output. orch SHALL not start a program and SHALL need no extra for it. (REQ-406)

#### Scenario: Well-formed BPMN
- **WHEN** the user runs `orch flow show --level ticket --format bpmn`
- **THEN** the output parses as XML, has one `process` with `isExecutable="false"`, one `BPMNShape` per node and one `BPMNEdge` per edge

#### Scenario: Deterministic layout
- **WHEN** the same document is laid out twice
- **THEN** both outputs are equal

#### Scenario: Loop edges
- **WHEN** the ticket level is laid out
- **THEN** the target of `dispatch → implement` lies right of its source, and the waypoints of `attempt-gate → implement` run below the pool's lowest node

### Requirement: orch flow show is read-only and escapes configured names
`orch flow show` SHALL read only the configuration: no state, no instance lock, no `bd` call, no process start, no write. Every id and label in the output SHALL be escaped for the format, configured strings (repo and pipeline step names) included: Mermaid labels quoted with `#quot;`, DOT strings escaped, XML through the XML writer, control characters removed. (REQ-407)

#### Scenario: No side effects
- **WHEN** `orch flow show` runs in a workspace while another `orch run` holds the instance lock
- **THEN** it prints the flow, starts no `bd` and writes no file in the data directory

#### Scenario: Hostile label
- **WHEN** the renderers get a document whose node id and label are `a"];x[b` followed by a line break and `<y>`
- **THEN** the Mermaid label carries `#quot;`, the DOT string carries `\"`, the BPMN output parses as XML, no output holds the line break, and no format gains a node from the label

### Requirement: The documented flow diagrams are generated
`docs/architecture.md` SHALL hold one Mermaid block per level between `<!-- generated: flow <level> -->` and `<!-- end generated: flow <level> -->`, equal to `orch flow show --level <level> --format mermaid` for a repo with default `[general]` values (pipeline: the example steps named above the block). A test SHALL fail when a block differs and show the regenerated block. (REQ-408)

#### Scenario: Diagrams in step
- **WHEN** the docs test runs on the shipped docs and code
- **THEN** every generated block equals the renderer's output

#### Scenario: Stale diagram
- **WHEN** a node is added to the ticket level and the docs are not regenerated
- **THEN** the docs test fails and its message holds the new ticket block

### Requirement: Optional instance keys are validated
`flowdef.validate` SHALL accept an instance without the optional keys `role`, `loops`, `path` and `queue`, and SHALL return one line naming the instance for each invalid one: `role` not a string or `null`; `loops` with a key that is no bound id of the `ticket` level or a value that is no integer ≥ 0; a `path` record without the strings `step`, `start`, `end`, `outcome`, a finite `duration_s` ≥ 0, or a known `step`; `queue` no integer ≥ 1. A `bool` is no integer. (REQ-438)

#### Scenario: Valid overlay
- **WHEN** an instance has `role` `null`, `loops` `{"sendbacks": 2}`, `path` with one record at `ticket:implement` and `queue` 3
- **THEN** `validate` returns no line for it

#### Scenario: Unknown loop
- **WHEN** an instance has `loops` `{"retries": 1}`
- **THEN** `validate` returns a line naming the instance and `retries`

#### Scenario: Path at an unknown step
- **WHEN** a `path` record has the step `ticket:deploy`
- **THEN** `validate` returns a line naming the instance and `ticket:deploy`

#### Scenario: Boolean queue
- **WHEN** an instance has `queue` `true`
- **THEN** `validate` returns a line naming the instance and `queue`
