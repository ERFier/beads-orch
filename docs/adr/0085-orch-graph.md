# ADR-0085: `orch graph` and the filled instance layer of `orch-flow` v1

Status: Accepted · Date: 2026-10-31 · Candidate `beads-orch-fep` · Spec `openspec/changes/orch-graph` · Builds on [ADR-0080](0080-flow-show.md) (the `orch-flow` v1 document, its renderers and its compatibility rule), [ADR-0081](0081-state-in-beads.md) (the shared `orch` record in Beads), [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency), [ADR-0012](0012-change-label-and-ticket-hierarchy.md) (dotted ids, the `change:` label), [ADR-0022](0022-run-journal-and-usage.md) (the run journal) and [ADR-0041](0041-change-ticket-tree.md) (the change ticket tree); ADR-0044 Decision 5 (functional rules go to OpenSpec specs)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0143](0143-read-model-graph.md) (D4, D6): graph renders from the read model; ready-to-merge step and queue positions changed.

## Context

- **The user asked on 2026-10-07 to see how tickets relate** (`beads-orch-fep`). The relations are spread over Beads and orch's state: parent and child ids, `blocks` dependencies, `discovered-from` links of `orch backlog` findings, the review ticket and the ticket it reviews (`state.json` `reviews`, and since ADR-0081 the `review_of` field of the Beads metadata `orch`), a plan's tickets (`specs.record_plan`, the `tickets` of a spec record), a work package and the repo epic it was delegated to (`state.json` `wps`), and a question and the ticket it blocks (the question files' `blocks`). No command shows them together, and nothing machine-readable gives them to orch-ui (`beads-orch-izs`).
- **The user added on 2026-10-28 that the graph is the instance layer of the flow graph** (notes of `beads-orch-fep`). flow-show ([ADR-0080](0080-flow-show.md)) shipped the `orch-flow` v1 document with an empty instance layer (`instances`, `relations`) whose records link to a flow step as `<level>:<node>`, and `flowdef.validate` already checks those links. This ADR fills that layer, so that orch-ui can show where every ticket of a change stands, the queues, the path of a change with the measured time per step from the run journal, and the send-back loops with their counts, with the same renderers and formats as `orch flow show`.
- **The prerequisite is done.** The user decided on 2026-10-19 that state-in-beads (`beads-orch-1t6`) comes first; it was merged on 2026-10-31 ([ADR-0081](0081-state-in-beads.md)). The counters `attempts`, `review_rounds`, `sendbacks` and `replans` and the review mapping are now in the issue metadata `orch`, readable on any node through `bd`.
- **The data is there; only the view is missing.** Facts read from `develop` on 2026-10-31 (`src/beads_orch/flowdef.py`, `flowrender.py`, `beads.py`, `shared.py`, `state.py`, `journal.py`, `loop.py`, `cli.py`, `specs.py`, `kinds.py`, `gitops.py`, `util.py`; `docs/reference/flow-graph.md`, `docs/reference/labels.md`):
  - *The document.* `flowdef.build(cfg, db)` returns `orch-flow` v1 with `instances: []` and `relations: []`. An instance has the required string keys `id`, `kind`, `repo`, `title`, `status`, `step`; `kind` is one of `ticket`, `change`, `review`, `question`, `work-package`; `step` must name an existing `<level>:<node>`. A relation has `from`, `to`, `rel`. `flowdef.validate` checks exactly that; unknown keys pass. The compatibility rule of `docs/reference/flow-graph.md`: adding a key or value keeps `v` at 1.
  - *Renderers.* `flowrender.render(doc, fmt)` renders the levels for `text`, `mermaid`, `dot`, `bpmn` and `json`, escaping through `_identifier`, `_mermaid_label`, `_dot_str`, the XML writer and `flow.one_line`. `tests/unit/test_flow_docs.py` compares the generated docs blocks with the renderer output.
  - *Rows.* `beads.all_issues(db)` runs `bd list --all --limit 0 --json`. `bd show --json` adds `dependencies` (`id`, `status`, `dependency_type`); `bd list` rows of the fake `bd` carry no `dependencies`. A row may have `parent`; `specs.parents_of` reads it with the id check `gitops._ID_OK`. Closed rows carry `close_reason`; orch writes `Merged into <target>` (`gitops.do_merge`) and `Change merged into <base>`.
  - *Hold labels.* `beads.HOLD_LABELS` is a `frozenset` of `awaiting-review`, `needs-human`, `ready-to-merge` and `awaiting-repo`. `awaiting-review` and `ready-to-merge` sit on closed tickets (`beads.UNMERGED_LABELS`), `needs-human` and `awaiting-repo` on open ones.
  - *Roles.* `beads.role_of(row)` gives the role; `C.roles[role]["kind"]` its kind (`work`, `review`, `plan`, `replan`, `openspec-archive`, `delegate`, `answer`, …).
  - *Shared record.* `shared.parse(row)` returns the checked `orch` record or `None`; it holds the four counters, and on a review `review_of`, accepted only through `shared.review_of(row)`. `state.json` `tickets[<db>:<id>]` keeps the same counters locally.
  - *State.* `state.json` `reviews` maps `<db>:<review id>` to the implementation id; `wps` maps a system ticket to `{"db", "epic"}`; `specs[<db>:<folder>]` holds `change_ticket`, `epic` and `tickets`; `pipeline[<db>]` holds the current run (`steps`, `index`, `change_ticket`, `proposal`). Question files (`state.q_all`) hold `id`, `db`, `blocks`, `answerer`, `answer` and an optional `mirror` `{db, id}`.
  - *Journal* ([ADR-0022](0022-run-journal-and-usage.md)). `journal.read()` returns the valid lines of the local `runs.jsonl`: `agent` lines (`ticket`, `repo`, `kind`, `start`, `end`, `duration_s`, `status`), `gate` lines (`ticket`, `repo`, scope through `journal.gate_scope`, `duration_s`, `status`) and `pipeline` lines (`repo`, `change`, `step`, `outcome`, `duration_s`).
  - *Queue.* `cmd_queue` gets the dispatch order from `loop.dispatch_order(..., quiet=True)` without writing and without the instance lock. `orch queue`, `orch status` and `orch prompts show` use `load_state()` without the lock.
  - *Logging.* `util.log` prints to stdout, and `shared.parse` and `shared.review_of` call it for a malformed record or a `review_of` that is not the row's parent.
- **No saving is claimed.** The command adds reading `bd` calls when a person or orch-ui runs it. The Workflow follow-up of the change measures how many calls and how long one run takes in this workspace.

This ADR takes the candidate `beads-orch-fep`.

Goals: one command that shows how tickets, changes, reviews, questions and work packages relate, across all repos; the filled instance layer of `orch-flow` v1 as the data source of orch-ui, each instance linked to its flow step, with queue position, loop counts and measured durations; no change to `orch flow show` output or to anything orch runs. Non-goals: duration estimates (`beads-orch-esx`); the UI itself and a live event stream (`beads-orch-izs`); wait reasons per ticket (`orch queue --all` keeps them); separating the change node `decisions` from `tickets`; a multi-repo plan level in the flow; writing anything to Beads, state or the journal.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/orch-graph`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/orch-graph). The ADDED requirements have the reserved ids REQ-430..REQ-438, each with class `spec` in the threat model's Requirement index.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-430 | orch graph selects the instances to show | orch-graph | ADDED |
| REQ-431 | Every instance is a classified Beads row | orch-graph | ADDED |
| REQ-432 | Every instance links to the flow step it stands at | orch-graph | ADDED |
| REQ-433 | Relations come from Beads, state and questions | orch-graph | ADDED |
| REQ-434 | Instances carry their loop counts and measured path | orch-graph | ADDED |
| REQ-435 | Instances carry their dispatch queue position | orch-graph | ADDED |
| REQ-436 | orch graph renders with the flow renderers | orch-graph | ADDED |
| REQ-437 | orch graph is read-only and treats ticket text as untrusted | orch-graph | ADDED |
| REQ-438 | Optional instance keys are validated | flow-show | ADDED |
| REQ-401 | One versioned graph document for flow and instances (`orch flow show` emits the instance layer empty, `orch graph` fills it) | flow-show | MODIFIED |

## Decision

### Decision 1: One document, the flow levels plus the filled instance layer (REQ-436)

`orch graph` returns `flowdef.build(C, C.system)` with `instances` and `relations` filled by the new module `graph.py`. The levels are the system repo's: the `change` and `ticket` levels and every bound are the same for all repos, and only the pipeline level differs. The same document type for `orch flow show` and `orch graph` means one validator, one set of renderers and one contract for orch-ui.

Rejected:

- **A second schema for relations:** two contracts for one UI, and the 2026-10-28 input asks for the instance layer.
- **Levels per repo:** the instance key `repo` is a single string, and only the pipeline level differs between repos.

### Decision 2: Selection (REQ-430)

`graph.select(rows_by_db, mode)`:

- **No argument (live work):** every row whose status is not `closed`, and every closed row with `awaiting-review` or `ready-to-merge`, in every repo of `all_dbs()`.
- **`<ticket>`:** the repo is found by `beads.find_db(tid, state)` (`state.json` `index`, else the repos in order); the selection is the ticket's root (`config.root_of`, else the ticket itself) and every row of that repo whose id starts with `<root>.`, closed rows included. Unknown ticket: exit 2.
- **`--change NAME`:** the rows labelled `change:NAME` in any repo, closed included, and their descendants by id prefix. `NAME` must pass `beads.change_value_ok`. No row: exit 2 naming the change.
- **One hop:** every row that a relation of Decision 5 links to a selected row is added, without its own relations beyond those to selected rows. So every relation has both ends and `validate` passes.

Rows come from one `beads.all_issues(db)` per repo. Dependencies come from the row when it carries `dependencies`, else from one `bd show <id> --json` per selected row; the ids passed are ids that `bd list` returned and that match `gitops._ID_OK`.

Rejected:

- **Always every closed row:** 649 rows in this repo on 2026-10-30, most finished long ago; the picture drowns, and every row costs a `bd show`.
- **`--repo`:** not asked for; the candidate says across all repos.

### Decision 3: Instances and their kinds (REQ-431)

Every instance is one Beads row; its `id` is `<repo>:<bead id>` (`config.key`), unique across repos. `repo` is the repo, `title` is `flow.one_line(row["title"])`. `status` is the first hold label of the row in the order `needs-human`, `awaiting-review`, `ready-to-merge`, `awaiting-repo`, else the row's `status`, through `flow.one_line`. `role` is `beads.role_of(row)` or `null`.

`kind`, first rule that applies:

1. `question`: a question file has the row as `id`, or as `mirror` id.
2. `work-package`: the row is a key of `state.json` `wps` in the system repo.
3. `change`: an epic without parent and without a dot in its id, labelled `change:<name>`.
4. `review`: the role's kind is `review`, or the row is a key of `state.json` `reviews`, or `shared.review_of(row)` names its parent.
5. `ticket`: everything else, epics included.

### Decision 4: The step table (REQ-432)

`graph.step_of(...)` returns `<level>:<node>`; first rule that applies.

`ticket`, `review` and `work-package`:

| Rule | Step |
|---|---|
| closed, close reason starts with `Merged into ` or `Change merged into ` | `ticket:merged` |
| label `needs-human` | `ticket:needs-human` |
| label `awaiting-review` | `ticket:review` |
| label `ready-to-merge` | `ticket:approval` |
| label `awaiting-repo` | `ticket:implement` |
| closed | `ticket:closed` |
| role kind `review` | `ticket:review` |
| role kind `replan` | `ticket:replan` |
| role kind `plan` | `change:plan` |
| role kind `openspec-archive` | `change:archive` |
| status `in_progress` | `ticket:implement` |
| otherwise (open, blocked, deferred) | `ticket:start` |

`question`: answered (an `answer` in its file) or closed → `ticket:closed`; open with answerer `human` → `ticket:needs-human`; open otherwise → `ticket:implement` (it was asked during an agent run and holds that run's ticket).

`change`:

| Rule | Step |
|---|---|
| closed | `change:done` |
| a repo's current pipeline run has this `change_ticket` and its current step is `propose` or `approve-proposal` | `change:<that step>` |
| an open descendant has role kind `plan`, `replan` or `openspec-archive` | `change:plan`, `change:replan` or `change:archive` (first in that order) |
| its spec record has `integration` true and no open descendant | `change:change-merge` |
| otherwise | `change:tickets` |

The close reason is untrusted text; only its prefix is compared. A wrong step costs a wrong picture, never an action.

Rejected:

- **A new instance key per state machine:** the link of an instance to a flow step is the point of the schema; a second key per machine would be a second contract.
- **`ticket:human-approval` for `ready-to-merge`:** it needs the approval rules of `gitops.hold_for_approval` to tell whether a human must approve; `ticket:approval` is where the ticket waits either way.

> **Note (2026-11-07):** The `ready-to-merge` row follows [ADR-0143](0143-read-model-graph.md) Decision 4: it stands at `ticket:human-approval`, `ticket:merge` or `ticket:approval` by the read model's approval decision (REQ-660, bug `beads-orch-uono`).

### Decision 5: Relations (REQ-433)

`{"from": A, "to": B, "rel": R}`, read "A R B". A Beads dependency keeps Beads' direction: A holds the dependency on B, so for `blocks` B blocks A, and for `discovered-from` A was found from B.

| `rel` | From → to | Source |
|---|---|---|
| `parent` | child → parent | row `parent` if it passes `_ID_OK`, else the id without its last `.<n>` |
| the dependency type (`blocks`, `discovered-from`, `related`, …) | the row holding the dependency → its target | `dependencies` of the row; type `parent-child` is skipped (covered by `parent`); the type passes through `flow.one_line(…, 40)` |
| `reviews` | review → reviewed ticket | `state.json` `reviews`, else `shared.review_of(row)` |
| `plans` | change → ticket | the `tickets` of the spec record whose `change_ticket` is the change, in the record's repo |
| `delegates` | work package → repo epic | `state.json` `wps` |
| `asks` | question → the ticket it blocks | question file `blocks` in its `db` |
| `mirrors` | mirror row → question | question file `mirror` |

Duplicates (same from, to, rel) are dropped. Relations are sorted by from, rel, to, so equal inputs give equal output.

### Decision 6: Optional overlay keys (REQ-434, REQ-435)

Four optional instance keys; `v` stays 1 (the compatibility rule of [ADR-0080](0080-flow-show.md): adding a key or value keeps `v` at 1).

- **`role`:** string or `null` (Decision 3).
- **`loops`:** object from a bound id of the ticket level to a count ≥ 0: `attempts`, `review-rounds`, `sendbacks`, `replans`, from `shared.parse(row)` when it returns a record, else from `state.json` `tickets[<db>:<id>]`; each counter the larger of both when both exist (as `shared.adopt` does). Absent when neither exists. orch-ui overlays a count on the edge carrying that bound.
- **`path`:** list of `{"step", "start", "end", "duration_s", "outcome"}` in journal order. Agent lines of the row's ticket and repo: kind `review` → `ticket:review`, `replan` → `ticket:replan`, `plan` → `change:plan`, every other kind → `ticket:implement`. Gate lines: scope `attempt` → `ticket:attempt-gate`, `integration` or `full` → `ticket:merge`. For a `change`: pipeline lines whose `change` is the key of the spec record whose `change_ticket` is the change, step `pipeline:<node>` of the first pipeline node for that step name. `outcome` is the line's `status` or `outcome`. A line whose step is not a node of the document is left out. Absent when no line matches. The journal is local: other nodes' runs are not in it.
- **`queue`:** the 1-based position in the order of `loop.dispatch_order(..., quiet=True)` over all repos, as `orch queue` prints it; absent for rows the loop would not start now. The review queue is the queued instances at `ticket:review`, the admission queue those at `ticket:start`.

Rejected:

- **Estimates:** a separate candidate (`beads-orch-esx`); `path` holds measured past durations only.
- **Wait reasons:** `orch queue --all` has them and they need more reads; `queue` holds only the position.

> **Note (2026-11-07):** The queue positions follow [ADR-0143](0143-read-model-graph.md) Decision 5: they number the read model's dispatch order, which leaves out tickets below a running ticket, as `orch queue` does (REQ-435).

### Decision 7: Validation of the optional keys (REQ-438)

`flowdef.validate` adds, per instance with the key: `role` a string or `null`; `loops` an object whose keys are bound ids of the document's `ticket` level and whose values are integers ≥ 0 (not `bool`); `path` a list of records with `step` (an existing `<level>:<node>`), `start`, `end`, `outcome` strings and `duration_s` a finite number ≥ 0 (not `bool`); `queue` an integer ≥ 1 (not `bool`). One line per problem, naming the instance. `orch graph` validates before printing, like `orch flow show`.

### Decision 8: Renderers (REQ-436)

`flowrender.render(doc, fmt)` gains an instance part that runs only when `instances` is not empty; with no instances, the output is byte-identical to today (the generated docs blocks prove it).

- **`text`:** the instance part replaces the level listing. A forest by `parent`, roots sorted by repo and id, two spaces per depth: `<id> [<kind>] <status> <role or -> @<step>`, then ` queue #<n>` and the non-zero loop counts (`attempts 1, sendbacks 2`) when present; below it one line `  ↳ <rel> <to id>` per relation other than `parent`, and one line `  path: <step> <duration>, …` with `journal.duration_text`. An instance whose parent is not in the document is a root.
- **`mermaid` / `dot`:** the instance graph: one subgraph (cluster) per repo, one node per instance labelled `<bead id> · <status> · <step>`, one edge per relation labelled with `rel`. The flow levels are not drawn (`orch flow show` draws them).
- **`bpmn`:** the levels as today, plus per node with instances one `textAnnotation` listing up to ten bead ids and `+<n> more`, one `association` to the node, and their diagram shapes and edges placed above the node. Node positions do not change.
- **`json`:** the document.

All text goes through the existing escaping helpers.

Rejected:

- **An instance overlay in Mermaid or DOT** (instances drawn onto the flow levels): unreadable beyond a few tickets; orch-ui overlays from JSON.
- **Leaving out BPMN:** the 2026-10-28 input asks for the same formats as `orch flow show`.

### Decision 9: Read-only, tolerant, untrusted (REQ-437)

`orch graph` takes no lock, writes no state, journal or file, makes only reading `bd` calls (`list`, `show`, `ready`; `find_db` included), starts no agent and emits no hook event. A repo whose `bd` call fails gets one stderr line `graph: <repo>: <reason>`; the others are still shown and the exit code is 1. Titles, labels, close reasons, dependency types, metadata, question files and journal text are data: parsed, checked, cut, escaped, and never an argument; only ids that pass `_ID_OK` are passed to `bd show`.

Stdout carries only the rendered output, so `orch graph --format json` can be piped into a JSON reader: every log line written while the document is collected (`util.log` prints to stdout, and `shared.parse` and `shared.review_of` log a malformed record) goes to stderr.

### Invariants

- **No push, branch move, merge, tag or hook event.** The command runs none of them, and nothing that orch runs reads `graph.py`.
- **`orch flow show` is unchanged:** its output in every format and the generated docs diagrams stay byte-identical.
- **`orch-flow` stays at `v` 1:** its required keys are unchanged; only optional instance keys and `rel` values are added.
- **No new dependency, `orch.toml` key, state field, result-file field, journal field, hook event or label.**
- **No `shell=True`:** `bd` is called through the existing argument-list helpers.
- **Untrusted data:** ticket text, metadata, question files and journal lines never become an argument or code (Decision 9).

## Implementation guidance

The tasks of `openspec/changes/orch-graph/tasks.md` (2.1–5.1) cut this into tickets; each names its tests. Two facts the plan found on `develop` (2026-10-31) bind the implementation:

- **The hold-label order is `graph.py`'s own.** `beads.HOLD_LABELS` is a `frozenset`, so it has no order. `graph.py` keeps the module tuple `HOLD_ORDER: tuple[str, ...] = ("needs-human", "awaiting-review", "ready-to-merge", "awaiting-repo")` for `status_of` and the step table, and a unit test in `tests/unit/test_graph.py` asserts `set(graph.HOLD_ORDER) == beads.HOLD_LABELS` and `len(graph.HOLD_ORDER) == len(beads.HOLD_LABELS)`, so a new hold label fails the test until it is placed in the order.
- **Logs go to stderr.** `util.log` prints to stdout, and `shared.parse` and `shared.review_of` log. `cli.cmd_graph` calls `graph.collect` inside `contextlib.redirect_stdout(sys.stderr)`, so every log line of the collection (including those of `loop.dispatch_order` and `beads`) goes to stderr; it prints the rendered output to the real stdout after the block. A unit test in `tests/unit/test_graph_cli.py` gives a row with malformed `orch` metadata and checks that `--format json` stdout parses as JSON and stderr holds the log line.

Modules and signatures:

- `src/beads_orch/graph.py` (new; imports `beads`, `config`, `flow`, `flowdef`, `gitops` (`_ID_OK` only), `journal`, `loop`, `shared`, `state`; nothing in the loop, the kinds or the pipeline imports it):
  - `HOLD_ORDER: tuple[str, ...]` (above).
  - `instance_id(db: str, tid: str) -> str` (`config.key`).
  - `status_of(row: dict) -> str`; `kind_of(db: str, row: dict, *, roles: dict, s: dict, questions: list[dict]) -> str` (Decision 3).
  - `step_of(db: str, row: dict, kind: str, *, roles: dict, s: dict, questions: list[dict], rows: dict[str, dict]) -> str` (Decision 4; `rows` is the repo's rows by id, for the descendants of a change).
  - `relations(selected: dict[str, list[dict]], *, s: dict, questions: list[dict], deps: dict[str, list[dict]]) -> list[dict]` (Decision 5; `deps` maps an instance id to its `dependencies`).
  - `select(rows_by_db: dict[str, list[dict]], mode: tuple[str, str | None], *, s: dict) -> dict[str, list[dict]]` with `mode` `("live", None)`, `("ticket", tid)` or `("change", name)` (Decision 2; the one-hop closure is applied by `collect` after the relations are known).
  - `loops_of(row: dict, local: dict | None) -> dict[str, int] | None`; `path_of(db: str, row: dict, kind: str, lines: list[dict], *, s: dict, nodes: set[str]) -> list[dict] | None`; `queue_positions(order: list[tuple[str, dict]]) -> dict[str, int]` (Decision 6).
  - `collect(mode: tuple[str, str | None]) -> tuple[dict, list[str]]`: reads `beads.all_issues` per repo of `all_dbs()`, `bd show` for dependencies when a row has none (ids checked with `gitops._ID_OK`), `load_state()` without the lock, `state.q_all()`, `journal.read()` and `loop.dispatch_order(..., quiet=True)`; a repo whose `bd` fails becomes a problem line `graph: <repo>: <reason>` and is skipped. Returns the document (Decision 1) and the problem lines.
  - Error paths: `select` raises `LookupError` with a message naming the unknown ticket or the change without rows; `cmd_graph` turns it into exit 2.
- `src/beads_orch/flowdef.py`: `validate` checks `role`, `loops`, `path` and `queue` when present (Decision 7); the `ticket` level's bound ids come from the document.
- `src/beads_orch/flowrender.py`: the instance part of `text`, `mermaid`, `dot` and `bpmn` (Decision 8), only when `instances` is not empty.
- `src/beads_orch/cli.py`: the subcommand `graph` with the optional positional `ticket`, `--change NAME` (mutually exclusive with it) and `--format {text,mermaid,dot,bpmn,json}` (default `text`), help for the command and every option, completion like the other choices. `cmd_graph(args) -> int`: a `--change` value that fails `beads.change_value_ok` or a ticket id that fails `_ID_OK` → stderr and exit 2; `LookupError` from the selection → stderr and exit 2; `validate` problems → stderr and exit 1; else print `render(doc, fmt)`, print the collection problems to stderr, and exit 1 when there are any, else 0.
- Tests, offline: `tests/unit/test_flowdef_validate.py` (REQ-438), `tests/unit/test_graph.py` (REQ-431, REQ-432), `tests/unit/test_graph_relations.py` (REQ-430, REQ-433), `tests/unit/test_graph_overlay.py` (REQ-434, REQ-435), `tests/unit/test_flowrender.py` and `tests/unit/test_flowrender_bpmn.py` (REQ-436, REQ-437 hostile titles), `tests/unit/test_graph_cli.py` (REQ-430 unknown ticket, REQ-437 read-only and one failing repo, stdout only the output), `tests/integration/test_req_graph.py` (one test with the fake `bd`: `orch graph --change <name> --format json` validates). No e2e test. The flow-show tests and `tests/unit/test_flow_docs.py` pass unchanged; no test is weakened.
- Docs: `docs/reference/flow-graph.md` (the instance id, the optional keys, the `rel` values and their direction, the kind rules and the step table or a link here, validation rule 6 extended; "orch emits both lists empty" becomes "`orch flow show` emits both lists empty"), `docs/architecture.md` (`graph.py` in the module map, a security-model line), `docs/reference/cli.md` and `README.md` (the command), `docs/security/threat-model.md` (Requirement index and assessment, by the security architect), one fragment `changelog.d/+orch-graph.added.md`.

## Consequences

- **New:** the CLI command `orch graph`; the module `graph.py`; the optional instance keys `role`, `loops`, `path`, `queue` and the relation values of `orch-flow` v1, documented in `docs/reference/flow-graph.md`. No `orch.toml` key, no state field, no result-file field, no journal field, no hook event, no label, no kind, no placeholder, no dependency.
- **Not BREAKING: `orch-flow` stays at `v` 1** (keys added, none removed), and `orch flow show` prints the same output. Readers of `orch-flow` v1 that ignore unknown keys, as the compatibility rule requires, read `orch graph` output unchanged.
- **Follow-ups:** `beads-orch-izs` (orch-ui) reads `orch graph --format json`; `beads-orch-esx` (estimates) may add a key to the `path` records, which keeps `v` at 1. The change's Workflow follow-up records instance and relation counts and measures one run (wall time, `bd` calls) in this workspace.
- **Security.** The command is read-only (no lock, no state, journal or file write, reading `bd` calls only, no agent, no hook event); every ticket-derived string is cut with `flow.one_line` and escaped per format; only ids that `bd list` returned and that pass `_ID_OK` reach `bd show`; the JSON output is untrusted data for its readers (orch-ui). The security architect adds the threat-model index lines REQ-430..REQ-438 and the assessment in a separate ticket.
- **Risks and trade-offs.**

  | Risk | Mitigation |
  |---|---|
  | Many `bd show` calls when `bd list` rows carry no dependencies: one per selected row. | The default selection is live work only; the Workflow follow-up measures call count and time in this workspace and files a ticket to read dependencies in one call if they dominate. |
  | The step table can be wrong after flow changes. | Unit tests per rule; `validate` catches a step that names no node; a wrong step changes only the picture, never an action. |
  | Pipeline lines carry the run's `change`, the change that started the run, so a `propose` line can sit on the previous change's path. | Accepted: the journal records it that way; changing it is a journal change. |
  | The journal is local: on a node that took the workspace over, `path` holds only its own runs. | Accepted; `loops` comes from the shared record and is complete on every node. |
  | `HOLD_LABELS` gains a label that `HOLD_ORDER` lacks. | The equality test of the implementation guidance fails until the order is updated. |

- **Migration:** none. A new command; `orch flow show`, the document's required keys and every stored file are unchanged, and no workspace changes its `orch.toml`.
