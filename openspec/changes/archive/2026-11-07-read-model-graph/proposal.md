# Proposal

## Why

- **Step E2 of the approved rework.** The user approved the architecture rework on 2026-11-05 (ADR-0119). ADR-0119 Decision 5 asks for one read model per pass that feeds every status view. E1 (`read-model`, ADR-0132, archived 2026-11-06) moved `orch status`, `pending` and `queue` onto it. The note under ADR-0119 Decision 5 says `orch graph` and `orch flow show` (E2, `beads-orch-elp4`) stay open. E2 is the next step of the pinned order in `docs/architecture-target.md`, after B3.
- **`graph.py` classifies Beads rows itself (code facts, develop 2026-11-07).**
  - `graph.kind_of`, `graph.step_of` and `graph.status_of` classify each row from its labels, status, role kind, question files, state records and the pipeline run. `services/readmodel.py` classifies the same rows for the other views.
  - `graph.collect` reads `beads.all_issues`, the question files, `state.json`, `journal.read()` and `tracker.get_many` itself.
  - `graph._queue` imports `cli` and `loop` and runs `loop.dispatch_order` with `cli.pause_inputs` and `open_by_db={}`. E1 kept `cli.pause_inputs` only for this caller.
  - `graph._queue` does not apply the running-ancestor filter that `orch queue` applies. REQ-435 says the graph shows "the order `orch queue` prints".
- **Bug `beads-orch-uono` (filed while fixing `beads-orch-k8hz`).** `graph.step_of` maps the label `ready-to-merge` to `ticket:approval` for every row. A sub-ticket that merges into its change branch needs no approval, yet it is drawn as waiting for approval. `orch status` and `orch pending` show it as `no approval needed: merges into its change branch <branch>` (REQ-617). The ticket level has the nodes `approval`, `human-approval` and `merge` (`flowdef.TICKET`), so the graph can tell the cases apart.
- **`flow.waiting` is dead (code facts, develop 2026-11-07).** It groups `ready-to-merge` with `awaiting-review` without a marker, as the bug says. `grep` finds no caller in `src/`. Only `tests/unit/test_flow.py::test_waiting_returns_sorted_keys_over_all_databases` calls it. The WIP set it once computed is now `app.admission.count_wip` (REQ-576), which keeps `awaiting-review` (`review`) and `ready-to-merge` (`queued`, `merging`) apart.

**No saving is claimed.** The graph reads its rows with one `bd list --all` per repo and takes the open rows from them, where today `loop.dispatch_order` reads `bd list` once more per repo. It adds one tip read per `ready-to-merge` row for the approval decision, as `orch status` makes. The Workflow follow-up counts the `bd` and `git` processes of `orch graph` before and after the release.

Candidates: beads-orch-elp4, beads-orch-uono

Coverage: beads-orch-elp4 full

Coverage: beads-orch-uono full

`orch flow show` emits an empty instance layer and reads no state (REQ-401, REQ-407). Its instance layer is the one `orch graph` fills, so moving `orch graph` to the read model covers both parts of `beads-orch-elp4`. `orch flow show` itself stays unchanged.

## What Changes

- **The graph is built from one read model (REQ-658).** `orch graph` calls `app.readmodel.build` with the new need `Need.GRAPH` and a scope (a ticket, a change, or live work). The builder reads each repo's rows once, fetches the dependencies of the selected rows with one batched `bd show` per repo, and reads the question files and the journal once. A repo whose read fails is left out and named in the model's `problems`, as `orch graph` reports it today.
- **Flow instances are classified once (REQ-659).** A new pure service module `services/flowview.py` holds the selection, the one-hop closure, the kind and step rules, the loop counts, the path and the relations. `services/readmodel.project` calls it and puts a `GraphView` into the read model. The rules stay those of the orch-graph spec. The change step reads the C2 change record (`store/changes.py`) and the pipeline run from the facts.
- **The ready-to-merge step follows the approval decision (REQ-660, bug `beads-orch-uono`).** A `ready-to-merge` row without `needs-human` stands at `ticket:human-approval` when a human must approve, at `ticket:merge` when no human must, and at `ticket:approval` while orch has not decided. The decision is E1's `approval_need`, so `orch status`, `orch pending` and `orch graph` agree.
- **`graph.py` only renders (REQ-661).** It turns the read model's instances and relations into the `orch-flow` document: it cuts and escapes text, adds the flow levels and validates. The old path is removed: the classification and selection functions of `graph.py`, `graph._queue`, `graph._with_dependencies`, `cli.pause_inputs` and `flow.waiting`. A boundary test keeps them out.
- **Queue positions come from the read model.** The positions are the read model's dispatch order, repo after repo, which is what `orch queue` prints. A ticket below a running ticket gets no `queue` (REQ-435, modified).
- **Docs.** ADR-0143, `docs/architecture.md`, `docs/architecture-target.md` (E2 done), `docs/guide/how/flow-graph.md`, `docs/reference/flow-graph.md`, and the fragments `changed` (elp4) and `fixed` (uono).

New:
- service: `services/flowview.py` with `GraphFacts`, `RowFacts`, `JournalStep`, `Scope`, `InstanceView`, `Relation`, `GraphView`, `select`, `closure`, `kind_of`, `step_of`, `loops_of`, `path_of` and `project_graph`;
- read model: the need `Need.GRAPH`, the field `ReadModel.graph` and the field `ReadModel.problems`;
- builder: the keyword `scope` of `app.readmodel.build`.

No new `orch.toml` key, CLI command or option, state field, hook event, Beads label, metadata key, result-file field, journal line type or dependency. The `orch-flow` document keeps `"v": 1` and its keys. No feature is added: the changed output belongs to the existing feature `flow-graph`, whose guide page is updated (proposer rule 7).

Removed (internal, no user-visible name): `graph.kind_of`, `step_of`, `status_of`, `HOLD_ORDER`, `loops_of`, `path_of`, `queue_positions`, `select`, `closure`, `relations`, `_all_relations`, `_with_dependencies`, `_queue`; `cli.pause_inputs`; `flow.waiting`.

Out of scope:
- `orch flow show` and the flow definition (`flowdef`), the renderers (`flowrender`) and the validator. Their output stays the same.
- The flow engine (F1 `flow-engine-shadow`, F2 `beads-orch-r28a`). The graph keeps drawing the label-based step; the engine does not feed it.
- New instance keys, for example the approval kind in the document. The step carries the answer.
- The loop's own decisions and the merge decision.
- `orch status`, `pending` and `queue`. Their output stays the same; the read model only gains a need they do not pass.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `read-model`: new requirements "The graph is built from one read model" (REQ-658), "Flow instances are classified once" (REQ-659), "The ready-to-merge step follows the approval decision" (REQ-660) and "The graph renders only from the read model" (REQ-661). No existing requirement changes.
- `orch-graph`: "Every instance links to the flow step it stands at" (REQ-432) sends a ready-to-merge row to the step of REQ-660; "Instances carry their dispatch queue position" (REQ-435) takes the read model's order, which leaves out tickets below a running ticket.

`flow-show` keeps its requirements; the in-flight change `flow-engine-shadow` modifies REQ-399, and this change does not touch it.

## Impact

- **Precondition.** This change builds on E1 (`read-model`, ADR-0132) and C2 (`unit-records-changes`, ADR-0131), both on develop. It follows B3 in the pinned order of `docs/architecture-target.md`; it uses no code of B3.
- **Code:**
  - `services/flowview.py` (new), `services/readmodel.py` (`Need.GRAPH`, `ReadModel.graph`, `ReadModel.problems`);
  - `app/readmodel.py` (the graph facts and `scope`);
  - `graph.py` (renders only), `cli.py` (`cmd_graph` passes the scope; `pause_inputs` removed), `flow.py` (`waiting` removed).
- **Tests:**
  - unit: the pure rules move from `tests/unit/test_graph.py`, `test_graph_relations.py` and `test_graph_overlay.py` to `tests/unit/test_flowview.py` and keep every case; new cases for REQ-659 and REQ-660;
  - unit: `tests/unit/test_readmodel_boundary.py` gains the `graph.py` check (REQ-661);
  - integration: the builder with `Need.GRAPH` in `tests/integration/test_readmodel_graph.py` (new), with the fake `bd` and temporary git repos;
  - the existing `tests/unit/test_graph_cli.py` and `tests/integration/test_req_graph.py` pass with every assertion kept; `tests/unit/test_dispatch_refusal.py` drops its stale patch of `cli.pause_inputs`, which `cmd_queue` no longer calls;
  - unit: the case of `test_waiting_returns_sorted_keys_over_all_databases` moves to the `count_wip` tests with the same rows and checks that the two labels land in `review` and `queued`, sorted; the test is retargeted, not dropped.
- **Invariants:** the read model stays read-only. No push, tag, branch move, state write, lock or hook event is added. Titles, labels, close reasons, dependency types, question files and journal text stay data; `graph.py` cuts and escapes them as today, and only ids that pass the ticket id check reach `bd show` (design "Invariants").
