# Design

## Context

The decisions rely on these facts (`src/beads_orch/flowdef.py`, `src/beads_orch/flowrender.py`, `src/beads_orch/beads.py`, `src/beads_orch/shared.py`, `src/beads_orch/state.py`, `src/beads_orch/journal.py`, `src/beads_orch/loop.py`, `src/beads_orch/cli.py`, `src/beads_orch/specs.py`, `src/beads_orch/kinds.py`, `src/beads_orch/gitops.py`, `docs/reference/flow-graph.md`, `docs/reference/labels.md`; ADR-0004, ADR-0012, ADR-0022, ADR-0041, ADR-0080, ADR-0081; 2026-10-31):

- **The document exists.** `flowdef.build(cfg, db)` returns `orch-flow` v1 with `instances: []` and `relations: []`. An instance has the required string keys `id`, `kind`, `repo`, `title`, `status`, `step`; `kind` is one of `ticket`, `change`, `review`, `question`, `work-package`; `step` must name an existing `<level>:<node>`. A relation has `from`, `to`, `rel`. `flowdef.validate` checks exactly that; unknown keys pass. The compatibility rule of `docs/reference/flow-graph.md`: adding a key or value keeps `v` at 1.
- **Renderers.** `flowrender.render(doc, fmt)` renders the levels for `text`, `mermaid`, `dot`, `bpmn` and `json`, escaping through `_identifier`, `_mermaid_label`, `_dot_str`, the XML writer and `flow.one_line`. `tests/unit/test_flow_docs.py` compares generated docs blocks with the renderer output.
- **Rows.** `beads.all_issues(db)` runs `bd list --all --limit 0 --json`. `bd show --json` adds `dependencies` (`id`, `status`, `dependency_type`); `bd list` rows of the fake `bd` carry no `dependencies`. A row may have `parent`; `specs.parents_of` reads it with the id check `gitops._ID_OK`. Closed rows carry `close_reason`; orch writes `Merged into <target>` (`gitops.do_merge`) and `Change merged into <base>`.
- **Hold labels** (`beads.HOLD_LABELS`): `awaiting-review` and `ready-to-merge` sit on closed tickets (`beads.UNMERGED_LABELS`), `needs-human` and `awaiting-repo` on open ones.
- **Roles.** `beads.role_of(row)` gives the role; `C.roles[role]["kind"]` its kind (`work`, `review`, `plan`, `replan`, `openspec-archive`, `delegate`, `answer`, …).
- **Shared record** (ADR-0081). `shared.parse(row)` returns the checked `orch` metadata record or `None`; it holds `attempts`, `review_rounds`, `sendbacks`, `replans`, and on a review `review_of`, accepted only through `shared.review_of(row)`. `state.json` `tickets[<db>:<id>]` keeps the same counters locally.
- **State.** `state.json` `reviews` maps `<db>:<review id>` to the implementation id; `wps` maps a system ticket to `{"db", "epic"}`; `specs[<db>:<folder>]` holds `change_ticket`, `epic` and `tickets`; `pipeline[<db>]` holds the current run (`steps`, `index`, `change_ticket`, `proposal`). Question files (`state.q_all`) hold `id`, `db`, `blocks`, `answerer`, `answer` and an optional `mirror` `{db, id}`.
- **Journal** (ADR-0022). `journal.read()` returns the valid lines of the local `runs.jsonl`: `agent` lines (`ticket`, `repo`, `kind`, `start`, `end`, `duration_s`, `status`), `gate` lines (`ticket`, `repo`, scope through `journal.gate_scope`, `duration_s`, `status`) and `pipeline` lines (`repo`, `change`, `step`, `outcome`, `duration_s`).
- **Queue.** `cmd_queue` gets the dispatch order from `loop.dispatch_order(..., quiet=True)` without writing and without the instance lock.
- **Read-only commands.** `orch queue`, `orch status` and `orch prompts show` use `load_state()` without the lock.

Goals:
- One command that shows how tickets, changes, reviews, questions and work packages relate, across all repos.
- The filled instance layer of `orch-flow` v1 as the data source of orch-ui, each instance linked to its flow step, with queues, loop counts and measured durations.
- No change to `orch flow show` output or to anything orch runs.

Non-goals:
- Estimates, a UI, live updates, writes.

### Requirement numbers

ADR-0044 Decision 5 puts functional rules into OpenSpec specs. The ADDED requirements get the reserved ids REQ-430..REQ-438 (`orch-agent ids REQ-`), each with class `spec` in the threat model's Requirement index. The ADR number ADR-0085 is reserved.

| ID | Requirement | Capability |
|---|---|---|
| REQ-430 | orch graph selects the instances to show | orch-graph |
| REQ-431 | Every instance is a classified Beads row | orch-graph |
| REQ-432 | Every instance links to the flow step it stands at | orch-graph |
| REQ-433 | Relations come from Beads, state and questions | orch-graph |
| REQ-434 | Instances carry their loop counts and measured path | orch-graph |
| REQ-435 | Instances carry their dispatch queue position | orch-graph |
| REQ-436 | orch graph renders with the flow renderers | orch-graph |
| REQ-437 | orch graph is read-only and treats ticket text as untrusted | orch-graph |
| REQ-438 | Optional instance keys are validated | flow-show |

## Decisions

### Decision 1: One document, the flow levels plus the filled instance layer

`orch graph` returns `flowdef.build(C, C.system)` with `instances` and `relations` filled by the new module `graph.py`. The levels are the system repo's (the `change` and `ticket` levels and every bound are the same for all repos; the pipeline level is the system repo's). The same document type for `orch flow show` and `orch graph` means one validator, one set of renderers and one contract for orch-ui.

Rejected: a second schema for relations (two contracts for one UI; the 2026-10-28 input asks for the instance layer); levels per repo (the `repo` key is a single string, and only the pipeline level differs).

### Decision 2: Selection

`graph.select(rows_by_db, mode)`:

- **No argument (live work):** every row whose status is not `closed`, and every closed row with `awaiting-review` or `ready-to-merge`, in every repo of `all_dbs()`.
- **`<ticket>`:** the repo is found by `beads.find_db(tid, state)` (`state.json` `index`, else the repos in order); the selection is the ticket's root (`config.root_of`, else the ticket itself) and every row of that repo whose id starts with `<root>.`, closed rows included. Unknown ticket: exit 2.
- **`--change NAME`:** the rows labelled `change:NAME` in any repo, closed included, and their descendants by id prefix. `NAME` must pass `beads.change_value_ok`. No row: exit 2 naming the change.
- **One hop:** every row that a relation of Decision 5 links to a selected row is added, without its own relations beyond those to selected rows. So every relation has both ends and `validate` passes.

Rows come from one `beads.all_issues(db)` per repo. Dependencies come from the row when it carries `dependencies`, else from one `bd show <id> --json` per selected row; the ids passed are ids that `bd list` returned and that match `gitops._ID_OK`.

Rejected: always every closed row (649 rows in this repo on 2026-10-30, most finished long ago); `--repo` (not asked for; the candidate says across all repos).

### Decision 3: Instances and their kinds

Every instance is one Beads row; its `id` is `<repo>:<bead id>` (`config.key`), unique across repos. `repo` is the repo, `title` is `flow.one_line(row["title"])`. `status` is the first hold label of the row in `HOLD_LABELS` order (`needs-human`, `awaiting-review`, `ready-to-merge`, `awaiting-repo`), else the row's `status`, through `flow.one_line`. `role` is `beads.role_of(row)` or `null`.

`kind`, first rule that applies:

1. `question`: a question file has the row as `id`, or as `mirror` id.
2. `work-package`: the row is a key of `state.json` `wps` in the system repo.
3. `change`: an epic without parent and without a dot in its id, labelled `change:<name>`.
4. `review`: the role's kind is `review`, or the row is a key of `state.json` `reviews`, or `shared.review_of(row)` names its parent.
5. `ticket`: everything else, epics included.

### Decision 4: The step table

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

Rejected: a new instance key per state machine (the step link is the point of the schema); `ticket:human-approval` for `ready-to-merge` (it needs the approval rules of `gitops.hold_for_approval`; `approval` is where the ticket waits either way).

### Decision 5: Relations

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

### Decision 6: Optional overlay keys

Four optional instance keys; `v` stays 1 (the compatibility rule).

- **`role`**: string or `null` (Decision 3).
- **`loops`**: object from a bound id of the ticket level to a count ≥ 0: `attempts`, `review-rounds`, `sendbacks`, `replans`, from `shared.parse(row)` when it returns a record, else from `state.json` `tickets[<db>:<id>]`; each counter the larger of both when both exist (as `shared.adopt` does). Absent when neither exists. orch-ui overlays a count on the edge carrying that bound.
- **`path`**: list of `{"step", "start", "end", "duration_s", "outcome"}` in journal order. Agent lines of the row's ticket and repo: kind `review` → `ticket:review`, `replan` → `ticket:replan`, `plan` → `change:plan`, every other kind → `ticket:implement`. Gate lines: scope `attempt` → `ticket:attempt-gate`, `integration` or `full` → `ticket:merge`. For a `change`: pipeline lines whose `change` is the key of the spec record whose `change_ticket` is the change, step `pipeline:<node>` of the first pipeline node for that step name. `outcome` is the line's `status` or `outcome`. A line whose step is not a node of the document is left out. Absent when no line matches. The journal is local: other nodes' runs are not in it.
- **`queue`**: the 1-based position in the order of `loop.dispatch_order(..., quiet=True)` over all repos, as `orch queue` prints it; absent for rows the loop would not start now. The review queue is the queued instances at `ticket:review`, the admission queue those at `ticket:start`.

Rejected: estimates (`beads-orch-esx`); wait reasons (`orch queue --all` has them and needs more reads).

### Decision 7: Validation of the optional keys

`flowdef.validate` adds, per instance with the key: `role` string or `null`; `loops` an object whose keys are bound ids of the `ticket` level and whose values are integers ≥ 0 (not `bool`); `path` a list of records with `step` (an existing `<level>:<node>`), `start`, `end`, `outcome` strings and `duration_s` a finite number ≥ 0; `queue` an integer ≥ 1. One line per problem, naming the instance. `orch graph` validates before printing like `orch flow show`.

### Decision 8: Renderers

`flowrender.render(doc, fmt)` gains an instance part that runs only when `instances` is not empty; with no instances, the output is byte-identical to today (the generated docs blocks prove it).

- **`text`:** the instance part replaces the level listing. A forest by `parent`, roots sorted by repo and id, two spaces per depth: `<id> [<kind>] <status> <role or -> @<step>`, then ` queue #<n>` and the non-zero loop counts (`attempts 1, sendbacks 2`) when present; below it one line `  ↳ <rel> <to id>` per relation other than `parent`, and one line `  path: <step> <duration>, …` with `journal.duration_text`. An instance whose parent is not in the document is a root.
- **`mermaid` / `dot`:** the instance graph: one subgraph (cluster) per repo, one node per instance labelled `<bead id> · <status> · <step>`, one edge per relation labelled with `rel`. The flow levels are not drawn (`orch flow show` draws them).
- **`bpmn`:** the levels as today, plus per node with instances one `textAnnotation` listing up to ten bead ids and `+<n> more`, one `association` to the node, and their diagram shapes and edges placed above the node. Node positions do not change.
- **`json`:** the document.

All text goes through the existing escaping helpers.

Rejected: an instance overlay in Mermaid or DOT (unreadable beyond a few tickets; orch-ui overlays from JSON); leaving out BPMN (the 2026-10-28 input asks for the same formats).

### Decision 9: Read-only, tolerant, untrusted

`orch graph` takes no lock, writes no state, journal or file, makes only reading `bd` calls (`list`, `show`, `ready`; `find_db` included), starts no agent and emits no hook event. A repo whose `bd` call fails gets one stderr line `graph: <repo>: <reason>`; the others are still shown and the exit code is 1. Titles, labels, close reasons, dependency types, metadata, question files and journal text are data: parsed, checked, cut, escaped, and never an argument; only ids that pass `_ID_OK` are passed to `bd show`.

### Invariants

- No push, branch move, merge, tag or hook event. Nothing that orch runs reads `graph.py`.
- `orch flow show` output and the generated docs diagrams are unchanged.
- `orch-flow` stays at `v` 1; its required keys are unchanged.
- No new dependency, `orch.toml` key, state field, journal field or label.

## Risks / Trade-offs

- **Many `bd show` calls** when `bd list` rows carry no dependencies: one per selected row. Mitigation: the default selection is live work only; the Workflow follow-up measures call count and time in this workspace.
- **The step table can be wrong** after flow changes. Mitigation: unit tests per rule; `validate` catches a step that names no node; a wrong step changes only the picture.
- **Pipeline lines carry the run's `change`**, which is the change that started the run, so a `propose` line can sit on the previous change's path. Accepted: the journal records it that way; changing it is a journal change.
- **The journal is local.** On a node that took over the workspace, `path` holds only its own runs.

## Migration Plan

None. A new command; `orch flow show` and the document's required keys are unchanged.

## Open Questions

None.
