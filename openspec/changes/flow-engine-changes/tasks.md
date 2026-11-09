# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command.

Reserved ids:
- ADDED requirements REQ-687 to REQ-690;
- ADR number ADR-0161.

If a function this file names was moved by an earlier merge, the task uses its new place and says so in the PR.

Where the tests go:
- **Unit:** the engine's rules of the change and archive levels with plain values, the rule and effect tables against the definition, the node derivation, the transition scan, `orch flow drift` on a journal file in a temporary directory.
- **Integration:** the plan, finish, archive, change merge, bug batch and mini change paths with the fake `bd` and temporary git repos.
- **e2e:** the existing change flows unchanged in what they check, and one flow that asserts the change and archive transition sequence.

No test may call a real model or a real `bd`. Requirement tests are named `test_req<n>_…`. A test of the old path is removed only together with the code it tests. Each of its checks that still applies moves to an engine test unchanged in what it checks (migration rule 2), and the PR lists where each one went.

Task order:
- 2.1 and 3.1 depend on 1.1.
- 4.1 depends on 2.1 and 3.1.
- 5.1 and 6.1 depend on 4.1.
- 7.1 depends on 5.1 and 6.1.
- 8.1 depends on 3.1 and 7.1.
- 9.1 depends on 7.1.
- 10.1 depends on 7.1 and 8.1.
- 11.1 depends on every other task.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0161-flow-engine-changes.md` with the transition inventory, and the security index.
  - The ADR records design Decisions 1–8 with their rejected alternatives, the invariants, the risks and the migration. It states the facts of the proposal's Why: the 18 record transition calls and their modules, the two finish places of a mini change, `to_unit()` returning a derived state, and the two mismatches of `flowdef.CHANGE` (`decisions`, `change-merge>done`).
  - **The inventory (design Decision 3).** Read `specs.py`, `archive.py`, `gitops.py`, `app/merge.py`, `app/admission.py`, `candidates.py` and `pipeline.py`. List every place that writes a change-level record, or the labels and status of a change epic or an archive ticket. Map each to an edge, a stay at a node, a hold, or out of scope (the pipeline level, the Resolution's own states, the archive ticket's ticket-level path). A place that fits none is added to the tables of Decisions 3 and 5 with its outcome and rule, and named in the PR.
  - It names the candidate `beads-orch-j1ot` (full), REQ-687 to REQ-690, and the modified REQ-648, REQ-652, REQ-665, REQ-399, REQ-400, REQ-401, REQ-405, REQ-609 and REQ-611. It names the one behaviour difference: the archive validation runs before the link rewrite.
  - Amendment notes:
    - under ADR-0119 Decision 1: F3 done, with a link;
    - under ADR-0144 Decisions 3 and 5: the change and archive levels follow the same order and refusal hold, in `app/changeflow`;
    - under ADR-0080 Decisions 1 and 2: the engine runs the change and archive levels, and the drift check leaves the change level;
    - under ADR-0131 Decision 3: change-level transitions are checked by the engine, and the record stores `node`;
    - under ADR-0139 "Migration plan": the pipeline level stays a description (out of scope of F3).
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0161` and the areas `architecture`, `flow` and `records`.
  - `docs/security/security-requirements.md`:
    - index lines for REQ-687 to REQ-690 as `flow-engine: <requirement name>`;
    - the renamed REQ-399;
    - a mapping paragraph saying why no risk is added: the outcomes and flags are fixed names from the code and the record, the engine moves no branch, a refusal holds instead of guessing, and `orch flow drift` keeps its escaping.
  - Files: `docs/adr/0161-flow-engine-changes.md`, `docs/adr/0119-target-architecture.md`, `docs/adr/0144-flow-engine-tickets.md`, `docs/adr/0080-flow-show.md`, `docs/adr/0131-unit-records-changes.md`, `docs/adr/0139-flow-engine-shadow.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Definition and engine

- [ ] 2.1 Change the definition and add the change-level rules (REQ-648, REQ-399, REQ-401, REQ-405; design Decisions 2, 3 and 5).
  - `flowdef.py`:
    - in `CHANGE`: remove `decisions` and its edges, add `plan>tickets:planned`, `done>replan:revised`, `tickets>change-merge:done`, `tickets>done:done`, `tickets>done:merged` and `tickets>done:epic closed`;
    - rename the archive edges to `archive>change-merge:integration branch` and `archive>done:no integration branch` if their ids differ, and make `change-merge>done:into base` with the base guards and `moves` `base`;
    - give the node `archive` the sub-level `archive`;
    - the level `ARCHIVE` of Decision 5;
    - `ENTRIES` (change: `plan`, `tickets`; archive: `start`), and the level in `DEFINITION` and `build()`;
    - stays in each node's label text.
  - `services/flowengine.py`:
    - the rules of the change and archive levels for the edges reachable from the entries;
    - the outcomes `plan-closed`, `replan-requested`, `tickets-done`, `archived`, `archive-failed`, `epic-closed` and `sent-back`, and the flag `openspec`;
    - building an engine checks that its rules match exactly the reachable edges.
  - `flowrender.py` and `cli.py`: five levels and `--level archive`. `docs/architecture.md`: regenerate the flow blocks and add the `archive` block (REQ-408).
  - Files: `src/beads_orch/flowdef.py`, `src/beads_orch/services/flowengine.py`, `src/beads_orch/flowrender.py`, `src/beads_orch/cli.py`, `docs/architecture.md`, `tests/unit/test_flowengine.py`, `tests/unit/test_flowdef.py`, `tests/unit/test_flowdef_validate.py`, `tests/unit/test_flow_cli.py`, `tests/unit/test_flowrender.py`, `tests/unit/test_flowrender_bpmn.py`.
  - Verify (unit, plain values):
    - the new REQ-648 scenarios as `test_req648_…`;
    - one parametrized case per engine-run edge of both levels: the edge is picked for its outcome and flags, and no other edge out of the same node is;
    - the rule table has the same edge ids as the reachable edges, and none for the proposal edges;
    - `validate` accepts the document;
    - the REQ-399, REQ-401 and REQ-405 scenarios as `test_req399_…`, `test_req401_…` and `test_req405_…`;
    - the existing BPMN and docs-diagram tests pass.
  - Gate: `python -m pytest -q tests/unit/test_flowengine.py tests/unit/test_flowdef.py tests/unit/test_flowdef_validate.py tests/unit/test_flow_cli.py tests/unit/test_flowrender.py tests/unit/test_flowrender_bpmn.py tests/unit/test_flow_docs.py tests/unit/test_ticketflow.py tests/unit/test_import_boundaries.py`

## 3. Records

- [ ] 3.1 Store the node of change-level records and archives (REQ-687, REQ-609, REQ-611; design Decision 1).
  - `core/units.py`: `node` on `ChangeRecord`, `BugBatchRecord`, `MiniChangeRecord` and `ArchiveRecord`; `to_unit()` returns the node. The derived `ChangeState` stays the property `state` (the condition of REQ-609).
  - `store/changes.py`: read and write `node`, and derive a missing node once on read by the rules of Decision 1. The Archive's rule reads its ticket's labels and status through a `rows` reader passed to the repository, as `store/tickets.py` takes one (ADR-0144); without a reader or a row it derives `start`.
  - The entry nodes: `plan_change` stores a new Change at `plan`, `candidates` a BugBatch at `tickets`, and `gitops.open_replan_change` a MiniChange at `tickets`. Nothing calls `fire` yet.
  - Files: `src/beads_orch/core/units.py`, `src/beads_orch/store/changes.py`, `src/beads_orch/specs.py`, `src/beads_orch/candidates.py`, `src/beads_orch/gitops.py`, `tests/unit/test_change_store.py`, `tests/unit/test_change_store_security.py`.
  - Verify (unit):
    - "Node in the unit view", "Record from an older orch" and "Entry nodes" of REQ-687 as `test_req687_…`;
    - one case per derivation rule;
    - the REQ-609 and REQ-611 scenarios as `test_req609_…` and `test_req611_…`;
    - a record with unknown keys keeps them;
    - the existing store tests pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_change_store.py tests/unit/test_change_store_security.py tests/unit/test_change_of.py tests/integration/test_req_shared_record.py tests/unit/test_replan_mini_change.py`

## 4. Composition

- [ ] 4.1 Add `app/changeflow.py`: `fire`, the effect registry and the refusal hold (REQ-687, REQ-688, REQ-665, REQ-652; design Decisions 4 and 6).
  - `fire(s, ref, outcome, *, flags=())` reads the record (an Archive through its change), asks the engine, runs the effect, re-reads, saves the node and publishes `UnitTransitioned` with the saved version.
  - `EFFECTS` keyed by (level, edge id), `effect(level, edge_id)` for legacy modules, and `NONE`.
  - A refusal: the node stays, the epic (an Archive's ticket) is held through `gitops.hold_human` with `flow: no edge for <outcome> at <node>`, one `no-rule` line is journaled, and one `flow refused:` log line per signature is written. A record without an epic is only journaled and logged.
  - `app/ticketflow.py`: the engine cache, the signature set and the limit of 20 are shared with `app/changeflow`. `report` takes the unit kind from the unit prefix.
  - Nothing in `specs`, `archive`, `gitops` or `app/merge` calls it yet.
  - Files: `src/beads_orch/app/changeflow.py` (new), `src/beads_orch/app/ticketflow.py`, `tests/unit/test_changeflow.py` (new), `tests/unit/test_ticketflow.py`, `tests/unit/test_flow_drift_cli.py`, `tests/unit/test_event_reactions.py`.
  - Verify (unit, with stub effects and a temporary data directory):
    - "Transition event" of REQ-687 as `test_req687_…`, with the subscribers `notifications`, `journal` and `follow-up` doing nothing for change-level units;
    - "Change refused" of REQ-665 as `test_req665_…`, and one shared signature limit over both modules;
    - "Effect fails" of REQ-688 as `test_req688_…`;
    - "Change-level unit kind" of REQ-652 as `test_req652_…`;
    - a refusal leaves the record version unchanged.
  - Gate: `python -m pytest -q tests/unit/test_changeflow.py tests/unit/test_ticketflow.py tests/unit/test_flow_drift_cli.py tests/unit/test_event_reactions.py tests/unit/test_event_reactions_boundary.py tests/unit/test_import_boundaries.py`

## 5. Change path

- [ ] 5.1 Let the engine drive Change, BugBatch and MiniChange (REQ-688; design Decisions 3 and 4).
  - `specs.py`:
    - `sync_specs` reports `plan-closed`, `tickets-done` (with `openspec` and `integration` from the record) and `archived`, and keeps its stays (`waiting_for`, open tickets) and the slot-0 rule;
    - `_finish`, clearing `open_plan` and the archive filing (adoption, `ensure_ticket` with the A3 priority call unchanged, `publish_created`, the Archive at `start`) are registered effects;
    - `_finish_or_merge` is removed;
    - `plan_change` reports `replan-requested` for a recorded folder.
  - `app/merge.py`: `change_ready` is the effect of `tickets>change-merge:done` and `archive>change-merge:integration branch`. `GitMergeEffects.after_close` fires `merged` for a change, bug batch or mini change instead of writing `finished()`, and the branch deletion moves into the effects.
  - `gitops.finish_closed_replans` fires `epic-closed`. Its branch rule and log line are the effect. The epic's `replan-done` stays.
  - Files: `src/beads_orch/specs.py`, `src/beads_orch/app/merge.py`, `src/beads_orch/gitops.py`, `src/beads_orch/app/changeflow.py`, `tests/integration/test_changeflow_sites.py` (new), `tests/unit/test_specs.py`.
  - Verify (integration, fake `bd`, temporary git repos):
    - the REQ-688 scenarios "Tickets done without archive or integration", "OpenSpec change files its archive", "Archived change with an integration branch", "Change merge done", "Late child" and "Mini change closed without a merge" as `test_req688_…`;
    - each engine-run change edge is taken once by a unit that takes it;
    - the existing tests pass unchanged: `test_change_merge`, `test_req_replan_mini_change_edges`, `test_flag_propagation`, `test_req_threat_tickets_to_change` and `test_snapshot_slots`.
  - Gate: `python -m pytest -q tests/integration/test_changeflow_sites.py tests/integration/test_change_merge.py tests/integration/test_req_replan_mini_change_edges.py tests/integration/test_flag_propagation.py tests/integration/test_req_threat_tickets_to_change.py tests/integration/test_snapshot_slots.py tests/unit/test_specs.py tests/unit/test_specs_plan.py tests/unit/test_app_merge_specs.py`

## 6. Archive path

- [ ] 6.1 Let the engine drive archive units (REQ-689; design Decision 5).
  - `archive.py`:
    - `process_archive` reports `cannot-run` (no `Spec:` line, invalid name), `dispatched`, `archived` (after the CLI, the delta-spec and lock checks and the validation, now in that order) and `archive-failed`;
    - the effect of `run>merge:archived` rewrites the links (`rewrite_links`, log line unchanged), commits and calls `merge_or_hold`;
    - an `OSError` of the rewrite is caught by `process_archive`, which fires `archive-failed` with today's text;
    - the effect of `run>needs-human:failed` resets and cleans the worktree, reopens the ticket and holds it with today's text;
    - `_drop_sent_back` fires `sent-back` from `merge` when it drops the branch.
  - `app/merge.py`: the merge epilogue fires `merged` for the Archive where `ChangeArchived` is published.
  - Files: `src/beads_orch/archive.py`, `src/beads_orch/app/merge.py`, `src/beads_orch/app/changeflow.py`, `tests/unit/test_archive.py`, `tests/integration/test_changeflow_sites.py`.
  - Verify (unit and integration, fake `bd`, temporary git repos):
    - each REQ-689 scenario as `test_req689_…`;
    - the `beads-orch-u634` link cases of `test_archive.py` pass unchanged;
    - `tests/e2e/test_openspec.py` passes unchanged.
  - Gate: `python -m pytest -q tests/unit/test_archive.py tests/integration/test_changeflow_sites.py tests/e2e/test_openspec.py`

## 7. Old path

- [ ] 7.1 Remove the change level from the drift check and scan for inline transitions (REQ-400, REQ-688; design Decision 8).
  - `flowdef.drift()`: drop the change level's code references. Keep the step-template, guard, bound-code and template-default checks.
  - A unit test scans `specs.py`, `archive.py`, `gitops.py`, `app/merge.py`, `app/admission.py`, `candidates.py` and `pipeline.py`. It looks for the record transitions `finished`, `merged`, `merge_pending`, `archive_filed` and `reopened` outside registered effects. Stay and hold writes are allowed.
  - The "Every edge has an effect" test of REQ-688 for the change and archive levels.
  - The feature `flow-engine` summary in `app/ticketflow.py` names the change and archive levels.
  - Files: `src/beads_orch/flowdef.py`, `src/beads_orch/app/ticketflow.py`, `tests/unit/test_flowdef.py`, `tests/unit/test_changeflow.py`, `tests/unit/test_changeflow_scan.py` (new).
  - Verify (unit):
    - the REQ-400 scenarios as `test_req400_…`, including "Engine-run levels are not checked here" for a change-level node;
    - the scan finds no inline transition;
    - `flowdef.drift()` returns nothing on the shipped code.
  - Gate: `python -m pytest -q tests/unit/test_flowdef.py tests/unit/test_changeflow.py tests/unit/test_changeflow_scan.py tests/unit/test_feature_registry.py tests/unit/test_feature_registry_module.py tests/unit/test_import_boundaries.py`

## 8. Status views

- [ ] 8.1 Place change-level units at their stored node (REQ-690; design Decision 7).
  - `services/flowview.py`: `_change_step` takes `change:<node>` from the record, and an archive ticket row takes `archive:<node>` from its change's Archive. The rules of REQ-432 stay for rows without a record.
  - `app/readmodel.py` passes the nodes into the graph facts.
  - Files: `src/beads_orch/services/flowview.py`, `src/beads_orch/app/readmodel.py`, `tests/unit/test_flowview.py`, `tests/integration/test_readmodel_graph.py`.
  - Verify (unit and integration):
    - each REQ-690 scenario as `test_req690_…`;
    - the existing graph tests pass with every assertion kept.
  - Gate: `python -m pytest -q tests/unit/test_flowview.py tests/integration/test_readmodel_graph.py tests/unit/test_graph_cli.py tests/integration/test_req_graph.py tests/unit/test_readmodel_boundary.py`

## 9. End to end

- [ ] 9.1 Show the engine on a change flow (REQ-687, REQ-688, REQ-689).
  - `tests/e2e/test_flow_engine_changes.py` (new): one OpenSpec change with an integration branch. It is planned, its tickets merge, it is archived and its change merge lands, all with the fake agent. Assert:
    - the change's `UnitTransitioned` sequence `plan → tickets → archive → change-merge → done`;
    - the Archive's sequence `start → run → merge → archived`;
    - no `flow-drift` journal line;
    - the epic, labels and log lines equal those of `tests/e2e/test_req_change_merge.py`.
  - Files: `tests/e2e/test_flow_engine_changes.py`, and fixes in `src/beads_orch/app/changeflow.py` or `src/beads_orch/services/flowengine.py` if needed.
  - Verify (e2e, fake agent and fake `bd`): the new test passes, and `test_flow_change_integration.py`, `test_req_change_merge.py`, `test_bug_batches.py`, `test_replan_mini_change.py`, `test_speckit.py` and `test_openspec.py` pass unchanged.
  - Gate: `python -m pytest -q tests/e2e/test_flow_engine_changes.py tests/e2e/test_flow_change_integration.py tests/e2e/test_req_change_merge.py tests/e2e/test_bug_batches.py tests/e2e/test_replan_mini_change.py tests/e2e/test_speckit.py tests/e2e/test_openspec.py`

## 10. Docs

- [ ] 10.1 Update the architecture pages and the guide, and add the fragment.
  - `docs/architecture.md`:
    - module map: `app/changeflow.py`;
    - the change and archive levels run by the engine, and the stored node;
    - the security model is unchanged.
  - `docs/architecture-target.md`: F3 is done, with a link to ADR-0161.
  - `docs/guide/how/flow-engine.md` (`Features: flow-engine`), within the 4 KB limit:
    - the engine also moves changes, bug batches, mini changes and archives;
    - a refused change-level transition holds the epic with a `flow:` reason;
    - details: ADR-0161.
  - `docs/reference/cli.md`: `orch flow show --level archive`, and the unit kinds of `orch flow drift`.
  - `changelog.d/+beads-orch-j1ot.changed.md`:
    - the engine drives the change-level units;
    - `orch flow show` has an `archive` level, no `decisions` node, and `change-merge → done` into base;
    - the archive validation runs before the link rewrite;
    - refused change-level transitions hold the epic.
  - Files: `docs/architecture.md`, `docs/architecture-target.md`, `docs/guide/how/flow-engine.md`, `docs/reference/cli.md`, `changelog.d/+beads-orch-j1ot.changed.md`.
  - Verify (unit): the docs-site, docs-reference and mechanism-guide tests pass, and `towncrier build --draft --version 0.0.0` shows the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_reference.py tests/unit/test_mechanism_guide.py tests/unit/test_flow_docs.py && towncrier build --draft --version 0.0.0`

## 11. Integration

- [ ] 11.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate flow-engine-changes --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate flow-engine-changes --strict`

## Workflow follow-up

- One week after the release, run `orch flow drift` on the system repo and each other repo. Each `no-rule` signature of a unit kind `change`, `bug-batch`, `mini-change` or `archive` is a transition the definition lacks. File one ticket per signature with an example unit.
- Over the same week, check the dispatcher log for `flow refused:` lines and the epics held with a `flow:` reason. Each one held a change that today's code would have moved, so file it as a bug.
- Over the same week, compare the `bd-calls` lines per pass and the pass time with the week before. The change claims no saving and adds no `bd` call, so a rise is a bug of design Decision 4.
