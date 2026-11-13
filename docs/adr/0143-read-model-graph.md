# ADR-0143: `orch graph` renders from the one read model

Status: Accepted · Date: 2026-11-07 · Candidates `beads-orch-elp4` (coverage: full) and `beads-orch-uono` (coverage: full) · Ticket `beads-orch-z7opo.3` · Spec `openspec/changes/read-model-graph` · Capabilities `read-model` (REQ-658 to REQ-661) and `orch-graph` (REQ-432 and REQ-435 modified) · Implements the read-model part of [ADR-0119](0119-target-architecture.md) Decision 5 for `orch graph` (step E2) · Builds on [ADR-0132](0132-read-model.md) (E1, the read model), [ADR-0131](0131-unit-records-changes.md) (C2, typed change-level records) and [ADR-0085](0085-orch-graph.md) (`orch graph`)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0144](0144-flow-engine-tickets.md) (D4): ticket/review rows with a record take their stored node; D4 table is only the fallback; [ADR-0161](0161-flow-engine-changes.md) (D6): change/archive rows with a record take their stored node; D6 rules only the fallback.

## Context

This is step E2 of the architecture rework the user approved on 2026-11-05 ([ADR-0119](0119-target-architecture.md)). ADR-0119 Decision 5 asks for one read model per pass that feeds every status view. E1 ([ADR-0132](0132-read-model.md), archived 2026-11-06) moved `orch status`, `pending` and `queue` onto it. The note under ADR-0119 Decision 5 left `orch graph` and `orch flow show` (E2, `beads-orch-elp4`) open. E2 is the next step of the pinned order in `docs/architecture-target.md`, after B3.

**`graph.py` classifies Beads rows itself** (code facts, `develop` 2026-11-07):

- `graph.kind_of`, `graph.step_of` and `graph.status_of` classify each row from its labels, status, role kind, question files, state records and the pipeline run. `services/readmodel.py` classifies the same rows for the other views.
- `graph.collect` reads `beads.all_issues`, the question files, `state.json`, `journal.read()` and `tracker.get_many` itself.
- `graph._queue` imports `cli` and `loop` and runs `loop.dispatch_order` with `cli.pause_inputs` and `open_by_db={}`. E1 kept `cli.pause_inputs` only for this caller.
- `graph._queue` does not apply the running-ancestor filter that `orch queue` applies, although REQ-435 says the graph shows "the order `orch queue` prints".

| Part of `graph.py` | Reads | Computes |
|---|---|---|
| `collect` | `beads.all_issues` per repo, `beads.find_db`, `state.json`, the question files, `journal.read()` | the document |
| `_with_dependencies` | `tracker(db).get_many(ids)`, one batch per repo | dependencies of selected rows |
| `_queue` | `beads.ready` per repo, `cli.pause_inputs`, then `loop.dispatch_order(..., open_by_db={})`, which reads `bd list` per repo | queue positions |
| `select`, `closure`, `_all_relations` | — | selection, one-hop closure, relations |
| `kind_of`, `step_of`, `status_of`, `loops_of`, `path_of` | `store.changes`, `store.runs`, `store.tickets`, `StateWorkPackages`, `shared.parse`, `shared.review_of`, `journal.gate_scope` | instance fields |

**Bug `beads-orch-uono`** (filed while fixing `beads-orch-k8hz`). `graph.step_of` maps the label `ready-to-merge` to `ticket:approval` for every row. A sub-ticket that merges into its change branch needs no approval, yet the graph draws it as waiting for approval, while `orch status` and `orch pending` show `no approval needed: merges into its change branch <branch>` (REQ-617). The ticket level of `flowdef.TICKET` has the nodes `approval`, `human-approval` and `merge`, with the edges `approval → merge` ("no human needed": approval off, a clear policy decision, or an integration member) and `approval → human-approval` ("human needed"), so the graph can tell the cases apart.

**`flow.waiting` is dead** (code facts, `develop` 2026-11-07). It groups `ready-to-merge` with `awaiting-review` without a marker. No caller in `src/` uses it; only `tests/unit/test_flow.py::test_waiting_returns_sorted_keys_over_all_databases` calls it. The WIP set it once computed is now `app.admission.count_wip` (REQ-576), which keeps `awaiting-review` (`review`) and `ready-to-merge` (`queued`, `merging`) apart.

The layer rules of `docs/architecture-target.md` apply: a service imports only `core`, `ports` and `services`, starts no process and touches no file; `app` is the composition root and may import legacy modules; only legacy modules (`cli`, `loop`, `graph`) import `app`.

**No saving is claimed.** The graph reads its rows with one `bd list --all` per repo and takes the open rows from them, where today `loop.dispatch_order` reads `bd list` once more per repo. It adds one tip read per `ready-to-merge` row for the approval decision, as `orch status` makes. The Workflow follow-up counts the `bd` and `git` processes of `orch graph` before and after the release.

`orch flow show` emits an empty instance layer and reads no state (REQ-401, REQ-407). Its instance layer is the one `orch graph` fills, so moving `orch graph` to the read model covers both parts of `beads-orch-elp4`; `orch flow show` itself stays unchanged.

Goals: `orch graph` builds one read model per run and renders only from it; the row classification of `graph.py` moves into a pure service and the old functions are removed; a `ready-to-merge` row stands at the step its approval decision gives, the same decision `orch status` and `orch pending` show; the queue positions are the order `orch queue` prints (REQ-435); the dead `flow.waiting` and the single-caller `cli.pause_inputs` are removed. Today's `orch graph` output stays the same except for REQ-660 and the queue positions of tickets below a running ticket.

Non-goals: `orch flow show`, `flowdef`, `flowrender` and `flowdef.validate`; the flow engine (F1 `flow-engine-shadow`, F2 `beads-orch-r28a`) feeding the graph; new instance keys or a new document version; changing `orch status`, `pending` or `queue`; the loop's own decisions and the merge decision.

## Decision

### Decision 1: The graph facts are a new need of the one read model

`services/readmodel.py` gets the flag `Need.GRAPH`, the field `ReadModel.graph` (a `GraphView`) and the field `ReadModel.problems` (a tuple of `graph: <repo>: <reason>` lines). Reading `ReadModel.graph` without `Need.GRAPH` raises `LookupError`, as E1's other needs do. `project` calls `flowview.project_graph(facts.graph, approvals, orders)` only with `Need.GRAPH`, with the approval views and the per-repo dispatch orders it already computes.

`orch graph` calls `build(s, Need.GRAPH | Need.FLOW, scope=Scope(ticket, change))`. `Need.FLOW` gives the dispatch order (Decision 5).

Rejected: a second, graph-only builder. Two builders would read the same rows in two ways, which is the problem ADR-0119 Decision 5 names (`docs/architecture-target.md`, "Status views").

Rejected: making every `orch status` gather the graph facts. Status would read the journal, every question file and every closed row, which it does not read today.

### Decision 2: The pure classification lives in `services/flowview.py`

`services/flowview.py` (new) imports only the standard library, `core` and `services`. It holds:

- the facts `GraphFacts`, `RowFacts`, `JournalStep` and `Scope`;
- the views `InstanceView`, `Relation` and `GraphView`;
- the pure functions `select`, `closure`, `kind_of`, `step_of`, `loops_of`, `path_of` and `project_graph`.

The rules are those of [ADR-0085](0085-orch-graph.md) Decisions 2–6 and the orch-graph spec (REQ-430 to REQ-435), moved without change except Decisions 4 and 5 of this ADR. The module does not cut or escape text: it keeps titles, labels, close reasons and dependency types as data. `graph.py` cuts them with `flow.one_line` when it renders, as today.

Rejected: adding the graph rules to `services/readmodel.py`. That module is already 444 lines; the graph part is about 400 more, and its tests are separate today (`test_graph*.py`).

Rejected: keeping the rules in `graph.py` and passing it read-model rows. `graph.py` would keep classifying, which the candidate forbids, and its rules could drift from the read model's (bug `beads-orch-uono` is such a drift).

### Decision 3: What the builder gathers with `Need.GRAPH`

`app/readmodel.build` gathers, with `Need.GRAPH`:

- **Rows.** One `beads.all_issues(db)` per repo. The open rows the other parts of `build` need are the rows whose status is not `closed`, so no `bd list` without `--all` is made for that repo. A repo whose read fails is left out and gets one line in `problems`; other needs keep raising as today.
- **Scope and root.** For a ticket scope, `beads.find_db` of its root, as `graph.collect` does. `flowview.select` gives the selected rows; an empty selection raises `LookupError(name)` unless a repo failed, as today.
- **Dependencies.** One `tracker(db).get_many(ids)` per repo for the selected rows that carry no `dependencies`. Only ids that pass the ticket id check (`gitops._ID_OK`, not starting with `-`) are passed. A failing call is one line in `problems`.
- **Per-row facts (`RowFacts`).** The row's id, title, status, labels, issue type, parent, close reason and dependencies; its role and role kind from `C.roles`; `shared.parse` counts; `shared.review_of`; the local ticket record counts and review mapping (`store.tickets`); whether it is a work-package key (`StateWorkPackages`). Ids that fail the id check are dropped from parent, dependency, review and mirror links here, so `flowview` never sees them. A dependency whose type is not a string, is `parent-child`, or is empty after `flow.one_line(type, 40)` is dropped here too, so the closure adds no far end for it, as today.
- **Change facts.** For each C2 record (`store.changes`, every state, `done` included): its key, `change_ticket`, `integration` and members. For each repo, the pipeline run's `change_ticket` and current step (`store.runs`).
- **Questions.** Every stored question (answered ones included): id, repo, answerer, answer present, `blocks` and mirror.
- **Journal.** `journal.read()` once; each line becomes a `JournalStep` with repo, type, ticket, agent kind, change, step name, gate scope (`journal.gate_scope`), start, end, duration and outcome. Lines whose fields have the wrong type are dropped here, as `path_of` drops them today.
- **Approvals.** The `ApprovalFacts` of each open `ready-to-merge` row, which `build` already gathers when `Need.TOOLS` is absent.
- **Flow nodes.** The node ids of `flowdef.build(C, C.system)` (the steps a path may name, and the pipeline node ids).

Rejected: reading the open rows with `open_issues` beside `all_issues`. That is two `bd list` calls per repo for rows the first call already returns.

### Decision 4: The ready-to-merge step follows the approval decision (REQ-660)

The ticket step table of [ADR-0085](0085-orch-graph.md) Decision 4 keeps its order. Only the `ready-to-merge` row changes. It applies after `needs-human`, so the approval kind `hold` never reaches it:

| Approval view of the row | Step |
|---|---|
| `needs_human` true (`required`, `policy-human`) | `ticket:human-approval` |
| `needs_human` false and kind `change-branch`, `approved`, `off` or `policy-auto` | `ticket:merge` |
| kind `undecided` | `ticket:approval` |
| no approval view (a closed row, or a tip that was not gathered) | `ticket:approval` |

The view is E1's `approval_need` of the row's `ApprovalFacts` ([ADR-0132](0132-read-model.md) Decision 3), so the step and the marker of `orch status` and `orch pending` come from one decision. `flow.waiting`, which grouped `ready-to-merge` with `awaiting-review`, has no caller and is removed. The WIP count keeps the two apart through `app.admission.count_wip` (REQ-576).

This replaces the rejected alternative "`ticket:human-approval` for `ready-to-merge`" of ADR-0085 Decision 4: the approval rules are now available as data, without `gitops.hold_for_approval`.

Rejected: one step `ticket:approval` with a new instance key for the approval kind. The ticket level already has the three nodes, and a new key needs a validator change (REQ-438) and a contract change for orch-ui.

Rejected: calling `cli._marker_text`. It formats text; the step needs the kind.

### Decision 5: Queue positions are the read model's order

`flowview.project_graph` numbers the read model's per-repo `order` ([ADR-0132](0132-read-model.md) Decision 5) repo after repo, in `all_dbs()` order, starting at 1. This is the order `loop.dispatch_order` yields, minus the tickets below a running ticket, which `orch queue` also leaves out. `graph._queue`, its `cli` and `loop` imports, and `cli.pause_inputs` are removed.

Rejected: keeping the unfiltered `loop.dispatch_order`. Then `orch graph` would number a ticket that `orch queue` does not list, against REQ-435.

### Decision 6: Change steps use all rows and the C2 record

`step_of` for a change instance takes:

- the pipeline run's `change_ticket` and step from the facts (`change:propose`, `change:approve-proposal`);
- the role kinds of the open descendants among **all** rows of the repo (`change:plan`, `change:replan`, `change:archive`);
- the C2 record ([ADR-0131](0131-unit-records-changes.md)) whose `change_ticket` is the instance's id: `change:change-merge` when the record has `integration` true and no descendant is open.

Today `step_of` gets the descendants among the selected rows only. Inside a selection that holds the change's whole tree (every scope that selects a change epic does), the result is the same. A change epic that enters only as a far end of a relation now gets the step of its real descendants.

The relation `plans` and the path's change key come from the same C2 records.

Rejected: the C2 derived state (`ChangeState`) as the step. `merge-pending` and `conflict` do not map one-to-one to the change level's nodes, and the step table would change beyond the candidate.

### Decision 7: `graph.py` only renders, and stays that way

After this change `graph.py` holds `Mode`, `collect` and the feature registration. `collect(mode)`:

1. calls `build` (Decision 1) inside `contextlib.redirect_stdout(sys.stderr)`, as today;
2. builds the flow levels with `flowdef.build(C, C.system)`;
3. turns each `InstanceView` into an instance dict, cutting title and status with `flow.one_line`, and each `Relation` into a relation dict, cutting a dependency type with `flow.one_line(..., 40)`; the relations are deduplicated and sorted by `from`, `rel`, `to` after the cut, as today;
4. returns the document and the model's `problems`.

`cli.cmd_graph` keeps its exit codes and messages.

Removed: `graph.kind_of`, `step_of`, `status_of`, `HOLD_ORDER`, `instance`, `instance_id`, `loops_of`, `path_of`, `queue_positions`, `select`, `closure`, `relations`, `_all_relations`, `_with_dependencies`, `_queue`, `_rows`, `_labels`, `_role`, `_role_kind`, `_questions_for`, `_is_open`, `_id`, `_id_ok`; `cli.pause_inputs`; `flow.waiting`.

`tests/unit/test_readmodel_boundary.py` gets a second check. It parses `graph.py` with `ast` and fails when:

- `graph.py` imports `beads`, `shared`, `journal`, `state`, `loop`, `cli`, `gitops`, `adapters.beads` or a `store` module;
- `graph.py` defines or calls one of the removed names.

It names the module and the import or the call.

Rejected: keeping the old functions as wrappers over `flowview`. Tests would keep patching them and the next view would call them again (migration rule 1 of ADR-0119).

## Requirements

| Id | Requirement | Capability | Delta |
|----|-------------|------------|-------|
| REQ-658 | The graph is built from one read model | read-model | ADDED |
| REQ-659 | Flow instances are classified once | read-model | ADDED |
| REQ-660 | The ready-to-merge step follows the approval decision | read-model | ADDED |
| REQ-661 | The graph renders only from the read model | read-model | ADDED |
| REQ-432 | Every instance links to the flow step it stands at (a `ready-to-merge` row goes to the step of REQ-660) | orch-graph | MODIFIED |
| REQ-435 | Instances carry their dispatch queue position (the read model's order, without tickets below a running ticket) | orch-graph | MODIFIED |

`flow-show` keeps its requirements; the in-flight change `flow-engine-shadow` modifies REQ-399, and this change does not touch it.

## Invariants

- **Read-only.** `build` with `Need.GRAPH` writes no state, takes no lock and starts no agent, gate or merge. It makes only reading `bd` calls (`list --all`, `ready`, `show`) and reads tips with `git rev-parse` for `ready-to-merge` rows. `orch graph` keeps "orch graph is read-only and treats ticket text as untrusted" (REQ-437).
- **No push, no branch move.** Nothing is pushed, tagged or moved. `adapters.git.GitVcs.merge_into` is untouched.
- **Hooks never stop the loop.** No hook event is added or emitted.
- **Untrusted text.** Titles, labels, close reasons, dependency types, metadata, question files and journal text stay data in the read model. `graph.py` cuts them with `flow.one_line` and `flowrender` escapes them per format, as today. Only ids that pass the ticket id check reach `bd show` or become a relation end (Decision 3). Only the prefix of a close reason is compared.
- **Compatibility.** No new `orch.toml` key, CLI command or option, state field, hook event, Beads label, metadata key, result-file field, journal line type or dependency. The `orch-flow` document keeps `"v": 1` and its keys. No feature is added: the changed output belongs to the existing feature `flow-graph`.
- **No runtime dependency** ([ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md)): `services/flowview.py` uses the standard library only.

## Rejected alternatives

Each decision lists its own. In short: a second, graph-only builder; gathering the graph facts for every `orch status`; the graph rules in `services/readmodel.py`; keeping the rules in `graph.py` over read-model rows; reading open rows with `open_issues` beside `all_issues`; one `ticket:approval` step with a new approval-kind key; calling `cli._marker_text`; the unfiltered `loop.dispatch_order`; the C2 `ChangeState` as the change step; the old functions as wrappers over `flowview`.

## Consequences and risks

- **One more read per `ready-to-merge` row.** The approval decision reads the row's tip. `orch status` makes the same reads. The Workflow follow-up counts the `git` processes.
- **Queue numbers change for tickets below a running ticket.** They lose their `queue` key. This is what REQ-435 asked for; the `changed` fragment names it.
- **`ready-to-merge` rows move.** A row that needs no human now stands at `ticket:merge`, one that needs a human at `ticket:human-approval` (bug `beads-orch-uono`); the `fixed` fragment names it. orch-ui reads the step as before; no key changes.
- **`all_issues` rows as open rows.** If `bd list --all` gave fewer fields than `bd list`, the dispatch filter would see less. The integration test of the builder task builds the read model with and without `Need.GRAPH` on the same fake rows and checks that `order` and the stages agree.
- **Patch targets move.** The tests of `graph.py`'s pure functions (`tests/unit/test_graph.py`, `test_graph_relations.py`, `test_graph_overlay.py`, 34 tests counted on 2026-11-07) import names that move to `services/flowview.py`. Each case moves with its assertion, and its facts are built as `RowFacts` instead of state dicts. No test is weakened or removed.
- **Overlap with in-flight changes.** `flow-engine-shadow` edits `docs/guide/how/flow-graph.md` (a link), and `tests/unit/test_graph_cli.py` must pass there unchanged. This change touches the same page in other lines; a merge conflict is textual.
- **Security:** no new risk. The read model is read-only and renders the same cleaned data as today. The security index lines belong to the security-architect ticket of this change.

## Implementation guidance

Order (one ticket each, from `openspec/changes/read-model-graph/tasks.md`):

1. `src/beads_orch/services/flowview.py` (new): frozen dataclasses `Scope(ticket: str | None, change: str | None)`, `RowFacts`, `JournalStep`, `GraphFacts`, `InstanceView`, `Relation(src: str, rel: str, dst: str)`, `GraphView`; the pure functions `select`, `closure`, `kind_of`, `step_of`, `loops_of`, `path_of` and `project_graph(facts: GraphFacts, approvals: Mapping[str, ApprovalView], orders: Mapping[str, Sequence[str]]) -> GraphView` (Decisions 2, 4, 5, 6). Tests: `tests/unit/test_flowview.py`, with every case moved from `tests/unit/test_graph.py`, `test_graph_relations.py` and `test_graph_overlay.py` (cases that check cutting or escaping stay with `graph.py`), plus REQ-659 and REQ-660 cases on plain approval views.
2. `Need.GRAPH`, `ReadModel.graph` and `ReadModel.problems` in `src/beads_orch/services/readmodel.py`, and the keyword `scope: Scope | None = None` of `app.readmodel.build` in `src/beads_orch/app/readmodel.py` (Decisions 1, 3). Tests: `tests/integration/test_readmodel_graph.py` (new, fake `bd` and temporary git repos; REQ-658, and the same `order` and stages with and without `Need.GRAPH`).
3. `graph.py` renders from the read model (Decision 7); remove the old path, `cli.pause_inputs` (and the stale patch in `tests/unit/test_dispatch_refusal.py`) and `flow.waiting` (its test case moves to the `count_wip` tests with the same rows and checks that the two labels land in `review` and `queued`, sorted). Tests: `tests/unit/test_graph_cli.py`, `tests/integration/test_req_graph.py`, every assertion kept.
4. The boundary check of `graph.py` in `tests/unit/test_readmodel_boundary.py` (REQ-661).
5. Docs: `docs/architecture.md` (module map row for `services/flowview.py`), `docs/architecture-target.md` (E2 done), `docs/guide/how/flow-graph.md`, `docs/reference/flow-graph.md`, fragments `changed` (`beads-orch-elp4`) and `fixed` (`beads-orch-uono`).

**Import cycle.** `services/readmodel.py` imports `services/flowview.py` at runtime (it calls `project_graph` and holds a `GraphView`). `services/flowview.py` refers to `services.readmodel.ApprovalView` only under `typing.TYPE_CHECKING` (with `from __future__ import annotations`), so the two modules do not import each other at runtime. `flowview` reads only the attributes `needs_human` and `kind` of an approval view and compares `kind` by its string value.

Error paths: a repo whose `bd list --all` fails is left out and named in `ReadModel.problems` as `graph: <repo>: <reason>`; a failing `get_many` is one more line there; an empty selection raises `LookupError(name)` unless a repo failed, and `cli.cmd_graph` keeps its exit 2 and messages; an unreadable tip gives an `undecided` approval view and so `ticket:approval`; reading `ReadModel.graph` without `Need.GRAPH` raises `LookupError`.

## Migration

1. This ADR.
2. `services/flowview.py` with its unit tests, moved from the `test_graph*.py` files.
3. `Need.GRAPH` in the read model and the builder.
4. `graph.py` renders from the read model; the old path is removed with `cli.pause_inputs` and `flow.waiting`.
5. The boundary test, the docs and the integration gate.

No state migration and no workspace action is needed: nothing is stored, and no configuration changes. Rollback is a code revert.

Out of scope: `orch flow show` and the flow definition (`flowdef`), the renderers (`flowrender`) and the validator; the flow engine (F1, F2); new instance keys; the loop's own decisions and the merge decision; `orch status`, `pending` and `queue`, whose output stays the same.
