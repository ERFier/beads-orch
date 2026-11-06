# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-620 to REQ-624;
- ADR number ADR-0133.

Where the tests go:
- **Unit:** the spec types, the service with in-memory ports (no process), the spec builders with stubbed lookups, the bus version rule, the parity rows and the AST guard.
- **Integration:** the port additions against git (contract tests), the switched `do_merge`, the recovery, the change-merge epilogue and the saved event version, all with the fake `bd` and temporary git repos.
- **e2e:** no new test. `tests/e2e/test_flow.py` and `tests/e2e/test_release_pipeline_flow.py` pass unchanged in what they check.

No test may call a real model or a real `bd`. No existing test is weakened or removed. A test that asserts an outbox key with `#1` or `#2` for a ticket now reads the saved record version and keeps its assertion otherwise. Requirement tests are named `test_req<n>_…`.

Task 3.1 depends on 2.1. Task 4.1 depends on 2.1 and 3.1. Task 4.2 depends on 4.1. Task 5.1 depends on 4.2. Task 6.1 depends on 4.2. Task 7.1 depends on every other task.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0133-merge-service.md` and the security index.
  - The ADR records design Decisions 1–7 with their rejected alternatives, the invariants, the risks and the migration.
  - It states the facts of the proposal's Why: the line ranges of `do_merge` and `_merge_change`, the 3 `_after_merge` sites, the 3 `loop.py` callers and the 26 test files.
  - It says that no saving is claimed, names the candidates `beads-orch-ycti` and `beads-orch-qxuxn` (both full), REQ-620 to REQ-624 and the capability `merge-service`.
  - It implements ADR-0119 Decision 3 for the ticket merges. It amends:
    - ADR-0119 Decision 3: the epilogue order close, transition, emit;
    - ADR-0122 Decision 4: ticket events take the saved record version, and the outbox rule stays for units without records;
    - ADR-0124 Decision 6: done by this step.

    Add an amendment note linking ADR-0133 under each amended decision.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0133` and the areas `architecture`, `merge` and `events`.
  - `docs/security/security-requirements.md`: index lines for REQ-620 to REQ-624 as `merge-service: <requirement name>`, and a mapping paragraph like the one of ADR-0125. Explain why no risk is added: branches still move only by `GitVcs.merge_into`, no new subprocess, push or input, and the gate command still comes from `gitops.test_cmd`.
  - Files: `docs/adr/0133-merge-service.md`, `docs/adr/0119-target-architecture.md`, `docs/adr/0122-events-outbox.md`, `docs/adr/0124-unit-records-tickets.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Types and ports

- [ ] 2.1 Add the merge types and the port additions (REQ-621; design Decisions 2, 3 and 5).
  - `core/merge.py` (new): `MergeKind` (the eight parity names), `ApprovalPolicy`, `ConflictHandling`, `AfterEffects`, `MergeSpec` and `MergeResult` as frozen dataclasses, standard library only.
  - `ports/merge.py` (new): the Protocol `MergeEffects` with `check`, `discarded`, `before_close`, `after_close` and `extra_events`.
  - `ports/vcs.py`: `SyncOutcome`, `Vcs.sync(checkout, target)` and `Vcs.head(rev, at=None)`. `adapters/git.py`: `GitVcs.sync` calls `gitops.ensure_base` through the module attribute, and `GitVcs.head` calls `gitops._head`.
  - `ports/gate_runner.py`: `GateOutcome.why` (default empty). `adapters/gate.py` (new): `GitGateRunner` over `gitops._gate_of` with `merge=True` and `changed_base=refs/heads/<target>`, mapping its `(ok, why, kind)` to `GateOutcome`.
  - `ports/units.py`: `TicketRepository.commit(record) -> TicketRecord`. `store/tickets.py`: `StateTickets.commit` puts the record, saves the copy with `state.save_state` and returns the record at the version that save stored.
  - `tests/fakes` or the unit tests: in-memory implementations of the new methods for the service tests of 3.1.
  - Files: `src/beads_orch/core/merge.py`, `src/beads_orch/ports/merge.py`, `src/beads_orch/ports/vcs.py`, `src/beads_orch/ports/gate_runner.py`, `src/beads_orch/ports/units.py`, `src/beads_orch/adapters/git.py`, `src/beads_orch/adapters/gate.py`, `src/beads_orch/store/tickets.py`, `tests/unit/test_merge_spec.py` (new), `tests/unit/test_ticket_store.py`, `tests/integration/test_contract_vcs.py`.
  - Verify:
    - unit: the spec types are frozen and compare by value, and every `MergeKind` value is a row of `MERGE_KINDS` in the parity test. `commit` returns the stored version in two cases: a copy alone, and a copy saved after another copy advanced the same entry ("Two jobs advance the same ticket" as `test_req623_…`);
    - integration (temporary git repos): `sync` and `head` against `GitVcs` and the fake in the contract test;
    - the import-boundary and port-boundary tests pass.
  - Gate: `python -m pytest -q tests/unit/test_merge_spec.py tests/unit/test_ticket_store.py tests/unit/test_import_boundaries.py tests/unit/test_port_boundaries.py tests/unit/test_core_vocabulary.py tests/integration/test_contract_vcs.py`

## 3. The service

- [ ] 3.1 Write `MergeService.merge` and `finish` (REQ-620, REQ-623; design Decisions 1, 4 and 5).
  - `services/merge.py` (new):
    - the sequence of Decision 1 and the epilogue of Decision 4, with today's kinds, texts and log lines from `gitops.do_merge` and `_after_merge`;
    - the transition `noted("Merged into <target> at <commit12>")` through `TicketRepository.commit`;
    - events with the saved version, except for a change unit, which keeps version 0.
  - `services/events.py`: `publish` keeps a version above 0 and numbers only version 0 by the outbox rule. A repeated key is logged as `events: <key> already stored; not published again`.
  - Nothing calls the service yet.
  - Files: `src/beads_orch/services/merge.py`, `src/beads_orch/services/events.py`, `tests/unit/test_merge_service.py` (new), `tests/unit/test_event_bus.py`.
  - Verify (unit, in-memory ports): each scenario of REQ-620 as `test_req620_…`. Also:
    - the order of the port calls for a passing merge;
    - "Failed close" (no publish, no transition);
    - a raising publish is logged and the merge still returns ok;
    - the bus keeps version 5 and numbers version 0, and "Repeated key" logs the line (`test_req623_…`);
    - the existing `tests/unit/test_event_bus.py` cases pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_merge_service.py tests/unit/test_event_bus.py tests/unit/test_import_boundaries.py`

## 4. Switch the callers and remove the old path

- [ ] 4.1 Build the specs and the effects in `app/merge.py` (REQ-621; design Decisions 2 and 3).
  - `app/merge.py` (new):
    - `ticket_spec(db, tid, s, target, *, decided, approved)` and `change_spec(...)` with today's rules;
    - `GitMergeEffects`, implementing `MergeEffects` over `gitops` through module attributes: the pre-merge checks in today's order, `_journal_discarded`, decision registration, `_finish_replan`, `remove_worktree` and `ChangeArchived`;
    - `merge_ticket(...)`, `finish_ticket(...)` and `finish_change(...)`, which build the service with `GitVcs`, `GitGateRunner`, the Beads tracker, `StateTickets` and `app.events.publish`.
  - Files: `src/beads_orch/app/merge.py`, `tests/unit/test_app_merge_specs.py` (new).
  - Verify (unit, stubbed `gitops` lookups): the scenarios of REQ-621 as `test_req621_…`. The pre-merge checks return the kinds `children`, `change`, `proposal` and `env` in today's order.
  - Gate: `python -m pytest -q tests/unit/test_app_merge_specs.py tests/unit/test_import_boundaries.py`

- [ ] 4.2 Move `do_merge`, the recovery and the change epilogue onto the service, and remove the old body (REQ-620, REQ-622, REQ-623, REQ-585; design Decisions 4–6).
  - `gitops.do_merge`: the `ValueError` for a target that may not move, the change-epic branch, then `app.merge.merge_ticket`. Remove its ticket body and `_after_merge`.
  - `gitops.finish_merged`: the ticket branch calls `app.merge.finish_ticket`.
  - `gitops._finish_change_merge`: calls `app.merge.finish_change` with the test budget as `before_close`, and keeps `change_merge`, `promote_change`, `done` and the branch deletion around it.
  - `_publish_merged` moves into the service and `GitMergeEffects`.
  - `kinds.py`: the no-change close commits its record write with `commit` and publishes `UnitClosed` with the saved version.
  - Update the docstrings that name `_after_merge` (`cli.py`, `beads.py`, `state.py`) to name the epilogue.
  - Tests: the tests that patch `_after_merge` or `_publish_merged` patch the service epilogue or `app.events.publish` instead and keep their assertions. Outbox keys of ticket events read the saved version.
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/kinds.py`, `src/beads_orch/app/merge.py`, `src/beads_orch/cli.py`, `src/beads_orch/beads.py`, `src/beads_orch/state.py`, `tests/integration/test_events_outbox.py`, `tests/integration/test_req_empty_branch.py`, `tests/integration/test_gitops.py`, `tests/unit/test_gitops.py`, `tests/unit/test_notify_text.py`, `tests/unit/test_event_reactions.py`, `tests/integration/test_release_flag.py`, `tests/integration/test_review_record.py`, `tests/integration/test_change_merge.py`, `tests/integration/test_req_shared_gate_failure.py`, `tests/integration/test_merge_service.py` (new).
  - Verify (integration, fake `bd`, temporary git repos): every test file that names `do_merge`, `_after_merge` or `_publish_merged` passes. Also:
    - "Recovery after a crash" and "Change merge epilogue" as `test_req622_…`;
    - "No-change close" and the REQ-585 scenarios "Ticket merge" and "Second merge of a reopened ticket" as `test_req623_…` and `test_req585_…`;
    - `tests/e2e/test_flow.py` and `tests/e2e/test_release_pipeline_flow.py` pass unchanged.
  - Gate: `python -m pytest -q tests/integration/test_merge_service.py tests/integration/test_events_outbox.py tests/integration/test_req_empty_branch.py tests/integration/test_gitops.py tests/unit/test_gitops.py tests/unit/test_notify_text.py tests/unit/test_event_reactions.py tests/unit/test_approval_forced.py tests/unit/test_loop_merge_queues.py tests/unit/test_short_commands.py tests/integration/test_release_flag.py tests/integration/test_review_record.py tests/integration/test_change_merge.py tests/integration/test_req_shared_gate_failure.py tests/integration/test_approval_merge.py tests/integration/test_approval_merge_head.py tests/integration/test_req_approval_head.py tests/integration/test_req_change_integration_sync.py tests/integration/test_req_change_integration_names.py tests/integration/test_gate_scope.py tests/integration/test_decisions_merge.py tests/integration/test_notify_events.py tests/integration/test_test_budget.py tests/integration/test_req_replan_mini_change_edges.py tests/integration/test_proposal_merge.py tests/integration/test_req_integration_conflicts.py tests/integration/test_gitops_release.py tests/integration/test_gate_rules.py tests/integration/test_req_merge_mechanics.py tests/e2e/test_flow.py tests/e2e/test_release_pipeline_flow.py`

## 5. Parity rows

- [ ] 5.1 Turn the two ticket rows of the parity matrix into checks (REQ-624; design Decision 7).
  - `tests/unit/test_architecture_parity.py`: `merge_events` builds the service with in-memory ports for `ticket-into-base` and `ticket-into-change-branch`. The xfail marker moves from the test to the parameters of the other six kinds, each still strict.
  - Files: `tests/unit/test_architecture_parity.py`.
  - Verify (unit): "Ticket kinds checked" as `test_req624_…`, or as the renamed parity test with the requirement in its docstring. The six other rows are reported as xfailed.
  - Gate: `python -m pytest -q tests/unit/test_architecture_parity.py`

## 6. Boundary check

- [ ] 6.1 The AST guard against a second ticket merge path (REQ-622; design Decision 7).
  - `tests/unit/test_merge_service_boundary.py` (new) scans `src/beads_orch`:
    - `merge_into` is called only in `services/merge.py`, `adapters/git.py` and the named paths of B2 and B3 (`gitops._merge_change`, `pipeline.py`);
    - a close with a `Merged into` reason happens only in `services/merge.py`;
    - `_after_merge` is not defined.
  - Files: `tests/unit/test_merge_service_boundary.py`.
  - Verify (unit): "Second path found" on a snippet, and a clean tree, as `test_req622_…`.
  - Gate: `python -m pytest -q tests/unit/test_merge_service_boundary.py tests/unit/test_import_boundaries.py`

## 7. Docs

- [ ] 7.1 Update the architecture pages and add the fragment.
  - `docs/architecture.md`: add `core/merge.py`, `ports/merge.py`, `services/merge.py`, `adapters/gate.py` and `app/merge.py` to the module map. Describe the ticket merge path and the one epilogue, and say that ticket events carry the saved record version.
  - `docs/architecture-target.md`: B1 is done with a link to ADR-0133. Migration rule 8 says the provisional rule applies only to units without records.
  - `docs/extending.md`: a ticket event's version is the saved record version, so versions of one ticket can skip numbers.
  - `changelog.d/+beads-orch-ycti.changed.md`: ticket merges run through one merge service. Ticket events are numbered by the ticket record, and a merged ticket gets the history line `Merged into <target> at <commit>`.
  - Files: `docs/architecture.md`, `docs/architecture-target.md`, `docs/extending.md`, `changelog.d/+beads-orch-ycti.changed.md`.
  - Verify (unit): the docs-site, extending and mechanism-guide tests pass, and `towncrier build --draft --version 0.0.0` shows the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_extending.py tests/unit/test_mechanism_guide.py && towncrier build --draft --version 0.0.0`

## 8. Integration

- [ ] 8.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate merge-service --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate merge-service --strict`

## Workflow follow-up

- Over the first two weeks after the release, compare the median pass time and the median time from `ready-to-merge` to the close with the week before, and report both numbers. They measure the extra save per merge.
- Check the dispatcher log of those two weeks for `events: … already stored; not published again`. Report each case with its ticket. Any case after the first 7 days is a bug.
- After the first ticket merge, check that its `UnitMerged` and `UnitClosed` keys carry the version stored in the ticket's `state.json` entry, and that the `merged` plugin hook ran once.
