# orch-graph Specification

## Purpose
TBD - created by archiving change orch-graph. Update Purpose after archive.

## Requirements

### Requirement: orch graph selects the instances to show
`orch graph [<ticket> | --change NAME]` SHALL print one `orch-flow` v1 document whose instance layer comes from every repo: without an argument the rows not closed and the closed rows labelled `awaiting-review` or `ready-to-merge`; with a ticket its root and every row below it; with `--change NAME` the rows labelled `change:NAME` and their descendants; plus every row a relation links to a selected row. An unknown ticket or change SHALL exit 2 naming it. (REQ-430)

#### Scenario: Live work
- **WHEN** repo `app` has the open ticket `app-1`, the closed ticket `app-2` labelled `ready-to-merge` and the closed ticket `app-3` without a hold label, and `orch graph --format json` runs
- **THEN** the instances are `app:app-1` and `app:app-2`

#### Scenario: One ticket's tree
- **WHEN** `orch graph app-4.2` runs and `app-4` has the children `app-4.1` (closed) and `app-4.2`, and `app-9` is open
- **THEN** the instances are `app:app-4`, `app:app-4.1` and `app:app-4.2`

#### Scenario: Far end added
- **WHEN** `orch graph app-4.2` runs and `app-4.2` is blocked by `app-7`
- **THEN** `app:app-7` is an instance and the relation from `app:app-4.2` to `app:app-7` with `rel` `blocks` is present (Beads' direction: the row holding the dependency is `from`)

#### Scenario: Change across repos
- **WHEN** `orch graph --change export` runs and the system repo has the change ticket `sys-1` labelled `change:export`, and repo `app` has `app-5` labelled `change:export` with the child `app-5.1`
- **THEN** the instances are `sys:sys-1`, `app:app-5` and `app:app-5.1`

#### Scenario: Unknown ticket
- **WHEN** `orch graph app-99` runs and no repo has `app-99`
- **THEN** the command exits 2 and stderr names `app-99`

### Requirement: Every instance is a classified Beads row
Every instance SHALL be one Beads row with `id` `<repo>:<bead id>`, `title` cut by `flow.one_line`, `status` its first hold label or else its Beads status, and `role` its role or `null`. Its `kind` SHALL be the first that applies of `question` (a question file names the row), `work-package` (in `state.json` `wps`), `change` (a top-level epic labelled `change:<name>`), `review` (role kind `review`, or a review mapping from state or Beads) and `ticket`, as in design Decision 3. (REQ-431)

#### Scenario: Review ticket
- **WHEN** row `app-4.2.1` has the role `reviewer` of kind `review`
- **THEN** its instance has `kind` `review` and `role` `reviewer`

#### Scenario: Change ticket
- **WHEN** row `app-4` is an epic labelled `change:export` without parent
- **THEN** its instance has `kind` `change`

#### Scenario: Hold label as status
- **WHEN** row `app-1` has status `open` and the label `needs-human`
- **THEN** its instance has `status` `needs-human`

#### Scenario: Same id in two repos
- **WHEN** repos `a` and `b` both have a row `x-1`
- **THEN** the document has the instances `a:x-1` and `b:x-1` and validates

### Requirement: Every instance links to the flow step it stands at
Every instance's `step` SHALL be chosen by the fixed table of design Decision 4 from the row's status, hold labels, close reason prefix, role kind, question file and the repos' pipeline runs, and SHALL name a node of the document. A `ready-to-merge` row without `needs-human` SHALL stand at the step its approval decision gives (read-model REQ-660). (REQ-432)

#### Scenario: Merged ticket
- **WHEN** row `app-1` is closed with the close reason `Merged into develop`
- **THEN** its step is `ticket:merged`

#### Scenario: Waiting for review
- **WHEN** row `app-2` is closed and labelled `awaiting-review`
- **THEN** its step is `ticket:review`

#### Scenario: Running
- **WHEN** row `app-3` has status `in_progress` and a role of kind `work`
- **THEN** its step is `ticket:implement`

#### Scenario: Waiting for dispatch
- **WHEN** row `app-5` is open, has a role of kind `work` and no hold label
- **THEN** its step is `ticket:start`

#### Scenario: Question for a human
- **WHEN** a question file `app-20` has the answerer `human` and no answer
- **THEN** the instance `app:app-20` has the step `ticket:needs-human`

#### Scenario: Change being proposed
- **WHEN** the system repo's pipeline run has the change ticket `sys-1` and stands at its `propose` step
- **THEN** the instance `sys:sys-1` has the step `change:propose`

#### Scenario: Change with open tickets
- **WHEN** change ticket `app-4` is open, the pipeline does not stand at it, and its open descendants have roles of kind `work`
- **THEN** its step is `change:tickets`

#### Scenario: Change member ready to merge
- **WHEN** row `app-4.2` is open, labelled `ready-to-merge`, and merges into the change branch of its change without approval
- **THEN** its step is `ticket:merge`, not `ticket:approval`

### Requirement: Relations come from Beads, state and questions
The document SHALL hold one relation per link of design Decision 5: `parent`, every Beads dependency except `parent-child` (from the row holding it, named by its type), `reviews`, `plans`, `delegates`, `asks` and `mirrors`. Duplicates SHALL be dropped and relations SHALL be sorted by `from`, `rel`, `to`. (REQ-433)

#### Scenario: Backlog finding
- **WHEN** `app-8` was filed by `orch backlog --from app-3` and both are selected
- **THEN** the relation `app:app-8` `discovered-from` `app:app-3` is present

#### Scenario: Review mapping from Beads
- **WHEN** `state.json` has no `reviews` entry for `app-3.1` and its `orch` record names `review_of` `app-3`
- **THEN** the relation `app:app-3.1` `reviews` `app:app-3` is present

#### Scenario: Delegated work package
- **WHEN** `state.json` `wps` maps system ticket `sys-2` to repo `app` and epic `app-6`
- **THEN** the relation `sys:sys-2` `delegates` `app:app-6` is present and `sys:sys-2` has kind `work-package`

#### Scenario: Question blocks a ticket
- **WHEN** question `app-20` blocks `app-7`
- **THEN** the relation `app:app-20` `asks` `app:app-7` is present

### Requirement: Instances carry their loop counts and measured path
An instance with a shared or local ticket record SHALL carry `loops`, the counts of the ticket level's bounds (`attempts`, `review-rounds`, `sendbacks`, `replans`), each the larger of the Beads and the local value. An instance with matching run-journal lines SHALL carry `path`, one record per line with `step`, `start`, `end`, `duration_s` and `outcome` as in design Decision 6, leaving out lines whose step is no node. Otherwise it SHALL carry neither key. (REQ-434)

#### Scenario: Send-back count
- **WHEN** the `orch` record of `app-3` has `sendbacks` 2 and `attempts` 1, and `state.json` has `attempts` 0 for it
- **THEN** its `loops` is `{"attempts": 1, "review-rounds": 0, "sendbacks": 2, "replans": 0}`

#### Scenario: Path from the journal
- **WHEN** the journal has an agent line for `app-3` in repo `app` with kind `work` and `duration_s` 120, then an attempt gate line with `duration_s` 40
- **THEN** the `path` of `app:app-3` has two records with the steps `ticket:implement` and `ticket:attempt-gate` and those durations

#### Scenario: No data
- **WHEN** `app-5` has no record and no journal line
- **THEN** its instance has no `loops` and no `path` key

### Requirement: Instances carry their dispatch queue position
An instance that the loop would start now SHALL carry `queue`, its 1-based position in the read model's dispatch order over all repos, repo after repo, which is the order `orch queue` prints. A ticket below a running ticket is not in that order. Other instances SHALL not carry `queue`. (REQ-435)

#### Scenario: Same order as orch queue
- **WHEN** `app-3` and `app-5` are ready and change `x` holding `app-5` is expedited
- **THEN** `app:app-5` has `queue` 1 and `app:app-3` has `queue` 2

#### Scenario: Below a running ticket
- **WHEN** `app-6` runs and its ready child `app-6.1` would pass the dispatch filter
- **THEN** `app:app-6.1` carries no `queue`, and `orch queue` does not list `app-6.1`

### Requirement: orch graph renders with the flow renderers
`orch graph` SHALL render through `flowrender.render`: `text` as a tree by `parent` with kind, status, role, step, queue position, loop counts, other relations and path; `mermaid` and `dot` as the instance graph, one cluster per repo; `bpmn` as the flow levels with a text annotation per node listing its instances; `json` as the document. The output SHALL validate before it is printed, and a document without instances SHALL render as before. (REQ-436)

#### Scenario: Text tree
- **WHEN** `orch graph app-4` runs and `app-4.2` is a child of `app-4`, stands at `ticket:review` and has `sendbacks` 1
- **THEN** stdout has the line of `app:app-4` and below it, indented, a line with `app:app-4.2`, `@ticket:review` and `sendbacks 1`

#### Scenario: Mermaid relations
- **WHEN** `orch graph --format mermaid` renders a document with the relation `app:app-8` `discovered-from` `app:app-3`
- **THEN** the output has one edge between the two nodes labelled `discovered-from`

#### Scenario: BPMN overlay
- **WHEN** `orch graph --format bpmn` renders a document with two instances at `ticket:review`
- **THEN** the output parses as XML, the `ticket` process has one `textAnnotation` naming both bead ids with an `association` to the `review` task, and every node shape has the position `orch flow show` gives it

#### Scenario: Flow show unchanged
- **WHEN** `orch flow show` renders in every format
- **THEN** the output equals the output before this change and the generated docs diagrams pass their test

### Requirement: orch graph is read-only and treats ticket text as untrusted
`orch graph` SHALL take no lock, write no file, make only reading `bd` calls, start no agent and emit no hook event. A repo whose `bd` call fails SHALL get one stderr line naming it, the other repos SHALL still be shown, and the exit code SHALL be 1. Titles, labels, close reasons, dependency types, metadata, question files and journal text SHALL be cut and escaped per format and SHALL never become an argument; only ids that pass the ticket id check SHALL be passed to `bd show`. (REQ-437)

#### Scenario: While orch run runs
- **WHEN** `orch graph` runs while `orch run` holds the instance lock
- **THEN** it prints the graph, exits 0, and `state.json` and the data directory's listing are unchanged

#### Scenario: One repo fails
- **WHEN** `bd list` fails in repo `b` and works in repo `a`
- **THEN** the output holds the instances of `a`, stderr has one line naming `b`, and the exit code is 1

#### Scenario: Hostile title
- **WHEN** a row's title is `a"];x[b` followed by a line break and `<y>`
- **THEN** the Mermaid label carries `#quot;`, the DOT string carries `\"`, the BPMN output parses as XML, no output holds the line break, and no format gains a node from the title
