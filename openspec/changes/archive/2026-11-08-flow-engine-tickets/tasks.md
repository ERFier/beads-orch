# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command.

Reserved ids:
- ADDED requirements REQ-662 to REQ-666;
- ADR number ADR-0144.

Precondition: B3 (`merge-service-rest`) and E2 (`read-model-graph`) are merged into develop before task 5.1 (B3) and task 8.1 (E2) start. They come before F2 in the pinned order of `docs/architecture-target.md`. If a function this file names was moved by them, the task uses its new place and says so in the PR.

Where the tests go:
- **Unit:** the engine's rules, counters and refusals with plain values (no process), both levels against the rule and effect tables, the node derivation of records, the label scan, `orch flow drift` on a journal file in a temporary directory.
- **Integration:** the work, review, approval, send-back and merge paths with the fake `bd`, the fake agent and temporary git repos, including the bound parity runs.
- **e2e:** the existing loop flows unchanged in what they check, and one flow that asserts the sequence of `UnitTransitioned` events.

No test may call a real model or a real `bd`. Requirement tests are named `test_req<n>_…`. A test of the shadow is removed only together with the shadow code it tests (task 7.1). Each of its checks that still applies moves to an engine test unchanged in what it checks (migration rule 2), and the PR lists where each one went.

Task order:
- 2.1 and 3.1 depend on 1.1.
- 4.1 depends on 2.1 and 3.1.
- 5.1 depends on 4.1.
- 6.1 and 6.2 depend on 5.1.
- 7.1 depends on 6.1 and 6.2.
- 8.1 depends on 3.1 and 7.1.
- 9.1 depends on 7.1.
- 10.1 depends on 7.1 and 8.1.
- 11.1 depends on every other task.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0144-flow-engine-tickets.md` with the transition inventory, and the security index.
  - The ADR records design Decisions 1–8 with their rejected alternatives, the invariants, the risks and the migration. It states the facts of the proposal's Why: the 21 observation calls, the 6 bound checks with their arithmetic, the 42 label lines, `to_unit()` returning `recorded`, and bug `beads-orch-hudns`.
  - **The inventory (design Decision 4).** Read `kinds.py`, `gitops.py`, `loop.py`, `cli.py` and `app/merge.py`. List every place that changes a ticket's or review ticket's label, Beads status, role or counter, and map it to an edge, a stay at a node, or a hold. A place that fits none of these is added to the table of Decision 4 with its outcome and rule, and named in the PR. Check each drift ticket that the F1 Workflow follow-up has filed by then against the table.
  - It names the candidate `beads-orch-r28a` (full), REQ-662 to REQ-666, the modified REQ-648, REQ-652, REQ-399, REQ-400, REQ-401 and REQ-405, the removed REQ-649 to REQ-651, and the one behaviour difference (a cyclic `escalate_to` chain).
  - Amendment notes:
    - under ADR-0119 Decision 1: F2 done, with a link;
    - under ADR-0139 Decisions 3–6: superseded by ADR-0144;
    - under ADR-0080 Decision 1: the engine runs the ticket and review levels;
    - under ADR-0080 Decision 2: the drift check leaves the ticket and review levels;
    - under ADR-0124: the node and `escalations` fields.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0144` and the areas `architecture`, `flow` and `records`.
  - `docs/security/security-requirements.md`:
    - index lines for REQ-662 to REQ-666 as `flow-engine: <requirement name>`;
    - the renamed REQ-399 and REQ-652;
    - REQ-649 to REQ-651 marked removed, as the file marks removed requirements;
    - a mapping paragraph saying why no risk is added: the outcomes and flags are fixed names from the code, the engine moves no branch, a refusal holds instead of guessing, and `orch flow drift` keeps its escaping.
  - Files: `docs/adr/0144-flow-engine-tickets.md`, `docs/adr/0119-target-architecture.md`, `docs/adr/0139-flow-engine-shadow.md`, `docs/adr/0080-flow-show.md`, `docs/adr/0124-unit-records-tickets.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Definition and engine

- [ ] 2.1 Complete the definition and add `fire` (REQ-648, REQ-399, REQ-401, REQ-405; design Decisions 2, 4 and 6).
  - `flowdef.py`:
    - the eight ticket edges of Decision 4 and the changed conditions;
    - the level `review` of Decision 6 as the sub-level of the ticket node `review`;
    - the bound `escalations` (no key; its value is the number of configured roles);
    - `--level review` in the document builder;
    - a short note in each node label text for the work that can end without an outcome.
  - `core/flow.py`: `FlowState`, `Transition` and `Refusal`. `services/flowengine.py`:
    - the rules of both levels with their counter changes (today's arithmetic per bound);
    - the outcomes `agent-failed`, `checks-failed`, `cannot-run`, `questions-routed` and `no-change`, and the flags `escalate-role` and `escalate-replan`;
    - `FlowEngine.fire`.
  - `expect` stays for the shadow until task 7.1. So that `tests/unit/test_flowshadow.py` stays green, add the new ticket edges to `app.flowshadow.OBSERVED` with the function that will fire them. The review level is not shadowed.
  - `flowrender.py` and `cli.py`: four levels, and `--level review`. `docs/architecture.md`: regenerate the flow blocks and add the `review` block (REQ-408).
  - Files: `src/beads_orch/flowdef.py`, `src/beads_orch/core/flow.py`, `src/beads_orch/services/flowengine.py`, `src/beads_orch/app/flowshadow.py`, `src/beads_orch/flowrender.py`, `src/beads_orch/cli.py`, `docs/architecture.md`, `tests/unit/test_flowengine.py`, `tests/unit/test_flowdef.py`, `tests/unit/test_flowdef_validate.py`, `tests/unit/test_flow_cli.py`, `tests/unit/test_flowrender.py`, `tests/unit/test_core_vocabulary.py`.
  - Verify (unit, plain values):
    - each REQ-648 scenario as `test_req648_…`;
    - one parametrized case per edge of both levels: the edge is picked for its outcome, condition and counters, and no other edge out of the same node is;
    - the arithmetic of each bound at the values 1, 2 and 4, compared with the Context of the design;
    - the rule table has the same edge ids as both levels;
    - `validate` accepts the document;
    - the REQ-399, REQ-401 and REQ-405 scenarios as `test_req399_…`, `test_req401_…` and `test_req405_…`;
    - the existing BPMN and docs-diagram tests pass.
  - Gate: `python -m pytest -q tests/unit/test_flowengine.py tests/unit/test_flowdef.py tests/unit/test_flowdef_validate.py tests/unit/test_flow_cli.py tests/unit/test_flowrender.py tests/unit/test_flowrender_bpmn.py tests/unit/test_flow_docs.py tests/unit/test_flowshadow.py tests/unit/test_core_vocabulary.py tests/unit/test_import_boundaries.py`

## 3. Records

- [ ] 3.1 Store the node and the escalation counter (REQ-662; design Decision 1).
  - `core/units.py`: `TicketRecord.node`, `TicketRecord.escalations`, `ReviewRecord.node`; `to_unit()` returns the node.
  - `store/tickets.py`: read and write `node` and `escalations`, and derive a missing node once on read by the rules of Decision 1. The approval decision comes from the stored approval, as `gitops.hold_for_approval` reads it. Nothing calls `fire` yet.
  - Files: `src/beads_orch/core/units.py`, `src/beads_orch/store/tickets.py`, `tests/unit/test_ticket_store.py`, `tests/integration/test_review_record.py`.
  - Verify (unit and integration):
    - "Node in the unit view" and "Record from an older orch" of REQ-662 as `test_req662_…`;
    - one case per derivation rule;
    - a record written by this version and read back keeps `node` and `escalations`;
    - a record with unknown keys keeps them;
    - the existing store tests pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_ticket_store.py tests/unit/test_ticket_store_boundary.py tests/unit/test_ticket_store_security.py tests/integration/test_review_record.py tests/integration/test_req_shared_record.py`

## 4. Composition

- [ ] 4.1 Add `app/ticketflow.py`: `fire`, the effect registry and the refusal hold (REQ-662, REQ-663, REQ-665; design Decisions 2, 3 and 5).
  - `fire(db, unit, outcome, *, flags=(), work=None)` does, in order:
    - reads the record (or the working copy of `kinds._work`);
    - calls the engine with the machine of the record's level (built once per process from `flowdef` and the configured bounds, as `flowshadow.machine()` does);
    - runs the edge's effect;
    - saves the node and counters;
    - publishes `UnitTransitioned` with the saved version;
    - returns the transition.
  - The registry `EFFECTS`, with `effect(edge_id)` for legacy modules to register with and the explicit `NONE`.
  - A refusal: the unit keeps its node, is held through `gitops.hold_human` with the reason `flow: no edge for <outcome> at <node>`, and gets one `flow-drift` journal line with `kind` `no-rule` and the rate-limited log line `flow refused: …` (20 signatures).
  - Nothing in `kinds`, `gitops` or `loop` calls it yet.
  - Files: `src/beads_orch/app/ticketflow.py` (new), `src/beads_orch/journal.py` (only if `append_flow_drift` needs `expected` `null`), `tests/unit/test_ticketflow.py` (new), `tests/unit/test_event_reactions.py`.
  - Verify (unit, with stub effects and a temporary data directory):
    - "Transition event" of REQ-662 as `test_req662_…` (the subscribers `notifications`, `journal` and `follow-up` do nothing for ticket and review units);
    - the REQ-665 scenarios "Outcome from the wrong node" and "Journal off" as `test_req665_…`;
    - "Effect fails" of REQ-663 as `test_req663_…`;
    - the log limit;
    - a refusal leaves the record version unchanged.
  - Gate: `python -m pytest -q tests/unit/test_ticketflow.py tests/unit/test_event_reactions.py tests/unit/test_event_reactions_boundary.py tests/unit/test_journal.py tests/unit/test_import_boundaries.py`

## 5. Work path

- [ ] 5.1 Let the engine drive the work path (REQ-663; design Decisions 3 and 4).
  - `loop.py`: `_run_ticket_job` fires `selected` only for a ticket at `start` or `needs-human`. A pick at `dispatch` or `implement` continues that node's work.
  - `kinds.py`:
    - `_process_work` fires `dispatched`, `agent-done`, `checks-passed`, `agent-failed`, `checks-failed`, `cannot-run`, `questions-routed`, `gate-red` (with `env-failure` when it applies), `gate-green` and `no-change`, and leaves the unit at its node for the stays of Decision 4;
    - `_fail` and `escalate` lose their bound checks and fire `gate-red` with `escalate-role` or `escalate-replan` from the role configuration;
    - the effects are registered: back to the implementer, escalation (`set_role`), the stop (`_stop_human` with triage), request a review, close without review, and the hand-over to the approval node;
    - the work-path `flowshadow.observe` calls and `_counts` are removed.
  - The review request's `create_child` key and the recovery of a pending review are unchanged.
  - Move the work-path cases of `tests/integration/test_flowshadow_sites.py` into `tests/integration/test_ticketflow_sites.py` (new). They now assert the stored node and the `UnitTransitioned` sequence instead of the observation.
  - Files: `src/beads_orch/loop.py`, `src/beads_orch/kinds.py`, `src/beads_orch/app/ticketflow.py`, `src/beads_orch/app/flowshadow.py` (the moved `OBSERVED` entries), `tests/integration/test_ticketflow_sites.py`, `tests/integration/test_flowshadow_sites.py`.
  - Verify (integration, fake `bd`, fake agent, temporary git repos):
    - the REQ-663 scenarios "Red gate below the bound", "Failure before the gate", "Retry is no new dispatch", "Escalation to another role", "Cyclic escalation chain" and "No change over the base" as `test_req663_…`;
    - "Bound parity" for `max_attempts` at 1, 2 and 4;
    - each edge of the work path is taken once by a ticket that takes it;
    - the existing tests pass unchanged: `test_req_no_change`, `test_req_no_change_after_sendback`, `test_req_needs_human_triage_flow`, `test_req_question_triage_flow`, `test_dispatch_refusal_flow` and `test_prompt_budget`.
  - Gate: `python -m pytest -q tests/integration/test_ticketflow_sites.py tests/integration/test_req_needs_human_triage_flow.py tests/integration/test_req_question_triage_flow.py tests/e2e/test_req_no_change.py tests/e2e/test_req_no_change_after_sendback.py tests/e2e/test_dispatch_refusal_flow.py tests/e2e/test_prompt_budget.py tests/unit/test_loop_ticket_job.py tests/unit/test_loop_interrupt.py`

## 6. Review, approval, send-back and merge

- [ ] 6.1 Let the engine drive review units (REQ-664; design Decision 6).
  - `kinds.py`:
    - `_process_review` fires the review unit's `dispatched`, `agent-failed`, `cannot-run`, `approved` and `changes-requested`, without its own `max_attempts` and `max_review_rounds` checks;
    - when the review unit reaches an end, `app/ticketflow` fires the reviewed ticket's verdict outcome;
    - the review-path observation calls, `_observe_verdict` and `_observe_unit` are removed.
  - `loop._recover_review` puts an adopted review unit at `start`. The review unit's reference is `review:<db>:<rid>`.
  - Files: `src/beads_orch/kinds.py`, `src/beads_orch/loop.py`, `src/beads_orch/app/ticketflow.py`, `tests/integration/test_ticketflow_sites.py`, `tests/unit/test_loop_orphan_review.py`.
  - Verify (integration, fake `bd`, fake agent, temporary git repos):
    - each REQ-664 scenario as `test_req664_…`;
    - "Bound parity" for `max_review_rounds` at 1, 2 and 4;
    - the existing tests pass unchanged: `test_cross_family_flow`, `test_review_requests_*` and `test_loop_orphan_review`.
  - Gate: `python -m pytest -q tests/integration/test_ticketflow_sites.py tests/unit/test_loop_orphan_review.py tests/e2e/test_cross_family_flow.py tests/integration/test_review_requests_approval.py tests/integration/test_review_record.py`

- [ ] 6.2 Let the engine drive approval, send-back and merge (REQ-663; design Decisions 3 and 5).
  - `gitops.py`:
    - `send_back` loses its bound check and its `frm` keyword, fires `base-conflict` or `merge-failed` from the stored node, and registers its effects;
    - `hold_for_approval` and `merge_or_hold` fire `approval-decided` with `human-needed` when it applies;
    - the merge queue fires `human-approved` for a unit at `human-approval` whose approval is stored;
    - the target-red wait stays at `merge`.
  - `cli.py`: `cmd_approve` drops its observation call and fires nothing (design Decision 3).
  - `app/merge.py`: the ticket merge epilogue (where B3 leaves it) fires `merged` with `integration` when it applies; `_observe_merged` is removed.
  - The remaining observation calls are removed.
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/cli.py`, `src/beads_orch/app/merge.py`, `src/beads_orch/app/ticketflow.py`, `tests/integration/test_ticketflow_sites.py`.
  - Verify (integration, fake `bd`, temporary git repos):
    - "Bound parity" for `max_sendbacks` at 1, 2 and 4 as `test_req663_…`;
    - each approval, send-back and merge edge is taken once by a ticket that takes it;
    - a held unit's re-check in the merge queue makes no transition;
    - the existing tests pass unchanged: `test_req_sendbacks`, `test_target_red_sendback`, `test_approve_records`, `test_approval_merge`, the merge service tests and the parity matrix.
  - Gate: `python -m pytest -q tests/integration/test_ticketflow_sites.py tests/e2e/test_req_sendbacks.py tests/integration/test_target_red_sendback.py tests/integration/test_approve_records.py tests/integration/test_approval_merge.py tests/unit/test_merge_service.py tests/integration/test_merge_service.py tests/unit/test_architecture_parity.py`

## 7. Old path

- [ ] 7.1 Remove the shadow and the ticket parts of the drift check (REQ-400, REQ-652, REQ-663; design Decisions 5 and 8).
  - Delete `src/beads_orch/app/flowshadow.py`. `report` and `render_report` move to `app/ticketflow.py`, and `cli.cmd_flow_drift` uses them. `FlowEngine.expect` is removed.
  - Rename the feature `flow-shadow` to `flow-engine` (docs `docs/guide/how/flow-engine.md, docs/reference/cli.md`), registered in `app/ticketflow.py`. In `hooks.BUILTIN_FEATURE_MODULES`, `beads_orch.app.ticketflow` replaces `beads_orch.app.flowshadow` (ADR-0095 Decision 5, project decision of 2026-11-05); the PR says so.
  - `flowdef.drift()`: drop the code-reference checks of the ticket and review nodes and the quoted-key check of the bounds. Keep the step-template, change-level, guard and template-default checks.
  - The label scan test of design Decision 3.
  - Remove `tests/unit/test_flowshadow.py`, `tests/integration/test_flowshadow_sites.py` and `tests/e2e/test_flow_shadow.py` after moving each check that still applies (list them in the PR):
    - the rate limit and the journal-off case go to `test_ticketflow.py`;
    - the clean flow goes to task 9.1;
    - "Every edge has a site" becomes "Every edge has an effect".
  - Files: `src/beads_orch/app/flowshadow.py`, `src/beads_orch/app/ticketflow.py`, `src/beads_orch/services/flowengine.py`, `src/beads_orch/flowdef.py`, `src/beads_orch/cli.py`, `src/beads_orch/hooks.py`, `docs/guide/how/flow-shadow.md` (renamed to `flow-engine.md`, content in 10.1), `tests/unit/test_flowshadow.py`, `tests/unit/test_ticketflow.py`, `tests/unit/test_flowdef.py`, `tests/unit/test_flow_drift_cli.py`, `tests/unit/test_ticketflow_labels.py` (new), `tests/integration/test_flowshadow_sites.py`, `tests/e2e/test_flow_shadow.py`.
  - Verify (unit):
    - "Every edge has an effect" of REQ-663;
    - the REQ-400 scenarios as `test_req400_…`, including "Engine-run levels are not checked here";
    - the REQ-652 scenarios pass unchanged on journal files with shadow lines and with `no-rule` lines;
    - the label scan finds no `awaiting-review`, `ready-to-merge` or `needs-human` change outside effects and holds;
    - `grep -rn flowshadow src/` is empty.
  - Gate: `python -m pytest -q tests/unit/test_ticketflow.py tests/unit/test_ticketflow_labels.py tests/unit/test_flowdef.py tests/unit/test_flow_drift_cli.py tests/unit/test_feature_registry.py tests/unit/test_feature_registry_module.py tests/unit/test_import_boundaries.py`

## 8. Status views

- [ ] 8.1 Place tickets and reviews at their stored node (REQ-666; design Decision 7).
  - `services/flowview.py` (from E2): `step_of` takes `<level>:<node>` from the record when there is one. The label rules stay for rows without a record.
  - `app/readmodel.py` passes the records' nodes into the graph facts.
  - Files: `src/beads_orch/services/flowview.py`, `src/beads_orch/app/readmodel.py`, `tests/unit/test_flowview.py`, `tests/integration/test_readmodel_graph.py`.
  - Verify (unit and integration):
    - each REQ-666 scenario as `test_req666_…`;
    - the existing graph tests pass with every assertion kept: rows without a record still get their label step.
  - Gate: `python -m pytest -q tests/unit/test_flowview.py tests/integration/test_readmodel_graph.py tests/unit/test_graph_cli.py tests/integration/test_req_graph.py tests/unit/test_readmodel_boundary.py`

## 9. End to end

- [ ] 9.1 Show the engine on a real loop flow (REQ-662, REQ-663, REQ-664).
  - `tests/e2e/test_flow_engine.py` (new): one ticket with the fake agent goes through a red gate, a retry, a review with changes requested, a second review that approves, and a merge into the base. Assert:
    - the ticket's `UnitTransitioned` sequence from `start` to `merged`;
    - the review units' sequences;
    - no `flow-drift` journal line;
    - the labels and status at each step equal those of `tests/e2e/test_flow.py`.
  - Files: `tests/e2e/test_flow_engine.py`, and fixes in `src/beads_orch/app/ticketflow.py` or `src/beads_orch/services/flowengine.py` if needed.
  - Verify (e2e, fake agent and fake `bd`): the new test passes, and `tests/e2e/test_flow.py`, `test_flow_parallel.py` and `test_flow_change_integration.py` pass unchanged.
  - Gate: `python -m pytest -q tests/e2e/test_flow_engine.py tests/e2e/test_flow.py tests/e2e/test_flow_parallel.py tests/e2e/test_flow_change_integration.py`

## 10. Docs

- [ ] 10.1 Update the architecture pages and the guide, and add the fragment.
  - `docs/architecture.md`:
    - module map: `app/ticketflow.py` replaces `app/flowshadow.py`;
    - the engine, the effect registry, refusals and the stored node;
    - the security model is unchanged.
  - `docs/architecture-target.md`: F2 is done, with a link to ADR-0144.
  - `docs/guide/how/flow-engine.md` (renamed from `flow-shadow.md`; mechanism-guide layout, `Features: flow-engine`). It covers:
    - what the engine does, and when it acts (every ticket and review transition of `orch run`);
    - what you see: the stored node in `orch graph`, the `flow:` hold reason, the `flow refused:` log line and `orch flow drift`;
    - what you can decide: release a refused unit by removing its label, and file a ticket for the missing edge;
    - details: ADR-0144 and the spec `flow-engine`.
  - Update the links in `docs/guide/how/flow-graph.md` and `docs/guide/how/run-journal.md`.
  - `docs/reference/cli.md`: `orch flow show --level review`, and `orch flow drift` reports refused transitions.
  - `changelog.d/+beads-orch-r28a.changed.md`: the engine drives tickets and reviews, `orch flow show` has a `review` level and the new edges, refused transitions hold the unit, and a cyclic `escalate_to` chain now stops at `needs-human`.
  - Files: `docs/architecture.md`, `docs/architecture-target.md`, `docs/guide/how/flow-engine.md`, `docs/guide/how/flow-graph.md`, `docs/guide/how/run-journal.md`, `docs/reference/cli.md`, `changelog.d/+beads-orch-r28a.changed.md`.
  - Verify (unit): the docs-site, docs-reference and mechanism-guide tests pass with the feature `flow-engine` covered, and `towncrier build --draft --version 0.0.0` shows the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_reference.py tests/unit/test_mechanism_guide.py tests/unit/test_flow_docs.py && towncrier build --draft --version 0.0.0`

## 11. Integration

- [ ] 11.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate flow-engine-tickets --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate flow-engine-tickets --strict`

## Workflow follow-up

- One week after the release, run `orch flow drift` on the system repo and each other repo. Each `no-rule` signature is a transition the definition lacks. File one ticket per signature with an example unit.
- Over the same week, check the dispatcher log for `flow refused:` lines and the `needs-human` holds with a `flow:` reason. Each one held a ticket that today's code would have moved, so file it as a bug.
- Over the same week, compare the `bd-calls` lines per pass, the pass time and the size of `state.json` with the week before. The change claims no saving and adds no `bd` call. A rise in `bd-calls` is a bug of design Decision 3. A `state.json` growth beyond the outbox pruning is a bug of design Decision 2.
