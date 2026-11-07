# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-658 to REQ-661;
- ADR number ADR-0143.

The modified requirements keep their ids, REQ-432 and REQ-435.

Where the tests go:
- **Unit:** these run in-process:
  - the pure rules of `services/flowview.py` on plain `GraphFacts`, including every case moved from `tests/unit/test_graph.py`, `test_graph_relations.py` and `test_graph_overlay.py`;
  - the ready-to-merge step (REQ-660) on plain approval views;
  - the boundary test;
  - `tests/unit/test_graph_cli.py`, which drives `cli.cmd_graph` with the fake `bd`.
- **Integration:** the builder with `Need.GRAPH`, with the fake `bd` and temporary git repos; `tests/integration/test_req_graph.py`.
- **e2e:** none. No loop behaviour changes.

No test may call a real model or a real `bd`. No existing test is weakened or removed: a case of a moved function moves with its assertion. A case that checks cutting or escaping stays with `graph.py`, which still cuts. Requirement tests are named `test_req<n>_…`.

**Order.** Task 2.1 comes first. Task 2.2 needs 2.1. Task 3.1 needs 2.2, and 3.2 needs 3.1. Tasks 3.1 and 3.2 both edit test files of `graph.py`, so they run in this order.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0143-read-model-graph.md` and the security index.
  - The ADR records:
    - design Decisions 1–7 with their rejected alternatives, the invariants, the risks and the migration;
    - the facts of the proposal's Why: the readers and classifiers of `graph.py`, `graph._queue` without the running-ancestor filter, bug `beads-orch-uono`, and the dead `flow.waiting`;
    - that no saving is claimed;
    - the candidates `beads-orch-elp4` (full) and `beads-orch-uono` (full), REQ-658 to REQ-661, the modified REQ-432 and REQ-435, and the capabilities `read-model` and `orch-graph`.
  - It implements the read-model part of ADR-0119 Decision 5 for `orch graph` (step E2) and builds on ADR-0132 (E1), ADR-0131 (C2) and ADR-0085 (orch graph). Extend the note under ADR-0119 Decision 5 in `docs/adr/0119-target-architecture.md`: E2 is done, link ADR-0143. Add a note under Decision 4 of `docs/adr/0085-orch-graph.md` that the `ready-to-merge` row follows ADR-0143 Decision 4, and under its Decision 6 that the queue positions follow ADR-0143 Decision 5.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0143` and the areas `architecture`, `graph` and `approval`.
  - `docs/security/security-requirements.md`: index lines for REQ-658 to REQ-661 as `read-model: <requirement name>`. No risk is added: the read model is read-only, makes only reading `bd` and `git` calls, and `graph.py` cuts and escapes the same data as today (design "Invariants").
  - Files: `docs/adr/0143-read-model-graph.md`, `docs/adr/0119-target-architecture.md`, `docs/adr/0085-orch-graph.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. The read model

- [ ] 2.1 The pure classification in `services/flowview.py` (REQ-659, REQ-660, design Decisions 2, 4, 5 and 6).
  - `services/flowview.py` (new) holds:
    - the frozen facts `GraphFacts`, `RowFacts`, `JournalStep` and `Scope`, and the views `InstanceView`, `Relation` and `GraphView`;
    - `select` and `closure` with the rules of ADR-0085 Decision 2 and 5;
    - `kind_of` and `step_of` with the tables of ADR-0085 Decisions 3 and 4, the ready-to-merge rows of design Decision 4, and the change rules of design Decision 6;
    - `loops_of` and `path_of` with ADR-0085 Decision 6;
    - `project_graph(facts, approvals, order)`, which numbers the per-repo orders repo after repo (design Decision 5).

    It keeps text as data: no cut, no escape. Imports: only the standard library, `core` and `services`.
  - Move every case of `tests/unit/test_graph.py`, `test_graph_relations.py` and `test_graph_overlay.py` that tests `kind_of`, `step_of`, `loops_of`, `path_of`, `queue_positions`, `select`, `closure` or `relations` into `tests/unit/test_flowview.py`, with its assertion, building `RowFacts` instead of state dicts. Cases of `instance`, `status_of` and the dependency type cut stay where they are until task 3.1.
  - Files: `src/beads_orch/services/flowview.py`, `tests/unit/test_flowview.py` (new), `tests/unit/test_graph.py`, `tests/unit/test_graph_relations.py`, `tests/unit/test_graph_overlay.py`.
  - Verify (unit, plain facts):
    - every moved case passes under its old name;
    - "Change member", "Approval required", "Undecided" and "Hold wins" of REQ-660 as `test_req660_…`, parametrized over the approval kinds of design Decision 4;
    - "Change merge from the record" and "Far-end change" as `test_req659_…`;
    - "Below a running ticket" as `test_req435_…` on an order without the child;
    - `tests/unit/test_import_boundaries.py` and `tests/unit/test_port_boundaries.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_flowview.py tests/unit/test_graph.py tests/unit/test_graph_relations.py tests/unit/test_graph_overlay.py tests/unit/test_import_boundaries.py tests/unit/test_port_boundaries.py`

- [ ] 2.2 The graph need in the read model and the builder (REQ-658, REQ-659, design Decisions 1 and 3).
  - `services/readmodel.py`: the flag `Need.GRAPH`, `Facts.graph`, `ReadModel.graph` (reading it without `Need.GRAPH` raises `LookupError`) and `ReadModel.problems`. `project` calls `flowview.project_graph` only with `Need.GRAPH`, with the approval views and the per-repo orders it already computes.
  - `app/readmodel.py`: `build(s, need, *, repo=None, scope=None)`. With `Need.GRAPH` it gathers the facts of design Decision 3: one `beads.all_issues` per repo with the open rows taken from them, the scope's root repo, the selection, one batched `tracker(db).get_many` per repo for selected rows without dependencies, the `RowFacts`, the change records of every state, the pipeline runs, every stored question, the journal steps and the flow node ids. A failing repo read becomes one `graph: <repo>: <reason>` line in `problems`. An empty selection raises `LookupError(name)` unless a repo failed. Without `Need.GRAPH`, `build` behaves as before.
  - Files: `src/beads_orch/services/readmodel.py`, `src/beads_orch/app/readmodel.py`, `tests/unit/test_readmodel.py`, `tests/integration/test_readmodel_graph.py` (new).
  - Verify:
    - unit: "Graph need not gathered" as `test_req658_…` in `test_readmodel.py`;
    - integration (fake `bd`, temporary git repos): "One list per repo" and "Failing repo" as `test_req658_…`, counting the fake `bd`'s calls; a ticket id starting with `-` or failing the id check never reaches `bd show`;
    - integration: the same fake rows built with `Need.FLOW` and with `Need.GRAPH | Need.FLOW` give the same `order` and stages per repo (design "Risks");
    - `tests/unit/test_readmodel.py`, `tests/unit/test_readmodel_build.py` and `tests/unit/test_readmodel_readonly.py` pass unchanged.
  - Gate: `python -m pytest -q tests/integration/test_readmodel_graph.py tests/unit/test_readmodel.py tests/unit/test_readmodel_build.py tests/unit/test_readmodel_readonly.py tests/unit/test_flowview.py tests/unit/test_import_boundaries.py`

## 3. The graph renders from the read model

- [ ] 3.1 `orch graph` from the read model, and the old path removed (REQ-432, REQ-435, REQ-659, REQ-660, REQ-661, design Decisions 5 and 7).
  - `graph.collect(mode)` calls `build(load_state(), Need.GRAPH | Need.FLOW, scope=...)` and renders the document as design Decision 7 says. `cli.cmd_graph` keeps its messages and exit codes.
  - Remove from `graph.py` every name design Decision 7 lists, `cli.pause_inputs` and `flow.waiting`.
  - Tests:
    - the remaining cases of `tests/unit/test_graph.py` (`instance`, `status_of`, the cut of titles and statuses) and of `test_graph_relations.py` (the dependency type cut) test the renderer through `graph.collect` with a stubbed read model, and keep their assertions;
    - `tests/unit/test_dispatch_refusal.py` drops its patch of `cli.pause_inputs`; `cmd_queue` does not call it (E1), so the test checks the same;
    - the case `test_waiting_returns_sorted_keys_over_all_databases` of `tests/unit/test_flow.py` moves to a `count_wip` test with the same rows. It checks that `awaiting-review` rows land in `review` and `ready-to-merge` rows in `queued`, each sorted over all repos.
  - Files: `src/beads_orch/graph.py`, `src/beads_orch/cli.py`, `src/beads_orch/flow.py`, `tests/unit/test_graph.py`, `tests/unit/test_graph_relations.py`, `tests/unit/test_graph_overlay.py`, `tests/unit/test_graph_cli.py`, `tests/unit/test_dispatch_refusal.py`, `tests/unit/test_flow.py`, `tests/integration/test_req_graph.py`.
  - Verify:
    - unit: every test of `tests/unit/test_graph_cli.py` passes with every assertion kept, `test_req437_…` (read-only, one repo fails, hostile title) included;
    - integration: "Same document" of REQ-659 as `test_req659_…` in `tests/integration/test_req_graph.py`: the fixture of `test_req430_graph_json_with_fake_bd` prints the same document as before, compared field by field;
    - integration: "Change member" of REQ-660 as `test_req660_…`: on one state, `orch graph --format json` gives `ticket:merge` for the change member and `orch pending` prints `no approval needed: merges into its change branch`;
    - unit: `tests/unit/test_flowrender.py`, `tests/unit/test_flow_cli.py` and `tests/unit/test_flowdef_validate.py` pass unchanged (`orch flow show` unchanged).
  - Gate: `python -m pytest -q tests/unit/test_graph.py tests/unit/test_graph_relations.py tests/unit/test_graph_overlay.py tests/unit/test_graph_cli.py tests/unit/test_flowview.py tests/unit/test_dispatch_refusal.py tests/unit/test_flow.py tests/unit/test_flowrender.py tests/unit/test_flow_cli.py tests/unit/test_flowdef_validate.py tests/integration/test_req_graph.py tests/integration/test_readmodel_graph.py`

- [ ] 3.2 The boundary test for `graph.py` (REQ-661, design Decision 7).
  - `tests/unit/test_readmodel_boundary.py` gets a check that parses `graph.py` with `ast`. It fails on an import of `beads`, `shared`, `journal`, `state`, `loop`, `cli`, `gitops`, `adapters.beads` or a `store` module, and on a definition or call of a name design Decision 7 removed. It names the module and the import or the call. It also fails when `cli.py` defines `pause_inputs` or `flow.py` defines `waiting`.
  - Remove anything the check still finds.
  - Files: `tests/unit/test_readmodel_boundary.py`, `src/beads_orch/graph.py`.
  - Verify (unit): "Boundary check on the tree" and "Old classification found" (a snippet) as `test_req661_…`; the existing `test_req618_…` cases pass unchanged; `tests/unit/test_import_boundaries.py` passes.
  - Gate: `python -m pytest -q tests/unit/test_readmodel_boundary.py tests/unit/test_import_boundaries.py tests/unit/test_graph_cli.py`

## 4. Docs and changelog

- [ ] 4.1 Update the docs and the changelog.
  - `docs/architecture.md`: the module map lists `services/flowview.py`; the `graph` entry says it renders from the read model; the `services/readmodel.py` and `app/readmodel.py` entries name `Need.GRAPH`.
  - `docs/architecture-target.md`: step E2 is done; link ADR-0143.
  - `docs/guide/how/flow-graph.md`, "What you see": a ready-to-merge ticket stands at `human-approval`, `merge` or `approval`, by the same decision `orch status` and `orch pending` show. Keep the page under 4096 bytes and the guide layout.
  - `docs/guide/how/merge-approval.md`: replace the sentence that says `orch graph` keeps showing every ready-to-merge unit at `ticket:approval`; `orch graph` now draws the same decision as a step. Keep the page under 4096 bytes.
  - `docs/reference/flow-graph.md`: the step table names the three steps of a ready-to-merge row, and the queue paragraph says that a ticket below a running ticket has no `queue`.
  - No feature registration changes. The changed output belongs to the existing feature `flow-graph`, registered in `graph.py` (proposer rule 7).
  - Fragments:
    - `changelog.d/+beads-orch-elp4.changed.md`: `orch graph` renders from the one read model of `orch status`, `pending` and `queue`; a ticket below a running ticket no longer gets a `queue` position, as in `orch queue`.
    - `changelog.d/+beads-orch-uono.fixed.md`: `orch graph` no longer draws every ready-to-merge ticket as waiting for approval; a change member that merges into its change branch stands at `merge`, one that needs a human at `human-approval`.
  - Files: `docs/architecture.md`, `docs/architecture-target.md`, `docs/guide/how/flow-graph.md`, `docs/guide/how/merge-approval.md`, `docs/reference/flow-graph.md`, `changelog.d/+beads-orch-elp4.changed.md`, `changelog.d/+beads-orch-uono.fixed.md`.
  - Verify (unit): the docs-site and mechanism-guide tests pass, the generated flow diagrams are unchanged, and `towncrier build --draft --version 0.0.0` lists both fragments.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_mechanism_guide.py tests/unit/test_flowdef.py && towncrier build --draft --version 0.0.0`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate read-model-graph --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate read-model-graph --strict`

## Workflow follow-up

- After the release, run `orch graph --format json` on beads-orch once with the release before and once with this release, on the same state. Count the `bd` and `git` processes each run starts. Report the numbers, and file a bug if this release starts more `bd` processes, or more `git` processes than one per ready-to-merge row.
- Compare the two documents instance by instance. File a bug for each difference other than the step of a ready-to-merge row and the `queue` of a ticket below a running ticket.
- Over the first week, when a change member is ready to merge, check that `orch graph` shows it at `ticket:merge` and `orch pending` shows `no approval needed: merges into its change branch`. File a bug for each disagreement.
