# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-642 to REQ-647;
- ADR number ADR-0138.

Where the tests go:
- **Unit:** the core types and the class map, the manager's rules with plain facts (no process), the facts builder from stubbed state and lookups, the parity row and the AST guard.
- **Integration:** `orch drain`, `orch undrain`, `orch status`, `orch queue --all` and `orch pipeline` with the fake `bd`; the pool's admission with threads.
- **e2e:** one loop flow with the fake agent where a drain finishes a reviewed ticket and starts no new one. The existing e2e flows pass unchanged in what they check.

No test may call a real model or a real `bd`. No existing test is weakened or removed. A test that names `slots`, `flow.wip_count` or `pool.Admission._reason` moves to the manager or the facts builder and keeps its assertions. Requirement tests are named `test_req<n>_…`.

Task 3.1 depends on 2.1. Tasks 4.1, 4.2 and 4.3 depend on 3.1. Task 5.1 depends on 4.1 and 4.2. Task 6.1 depends on 4.1, 4.2 and 4.3. Task 7.1 depends on 5.1. Task 8.1 depends on every other task.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0138-admission-manager.md` and the security index.
  - The ADR records design Decisions 1–9 with their rejected alternatives, the invariants, the risks and the migration.
  - It states the facts of the proposal's Why: the 3 reads of `wip_limit`, the 3 reads of `max_changes` in `pipeline.py`, the 339 lines of `slots.py`, `pool.Admission._reason` and the 25 test files.
  - It says that no saving is claimed, names the candidate `beads-orch-uyhw` (full), REQ-642 to REQ-647, the capability `admission` and the modified `dispatch-queue` and `read-model` requirements.
  - It implements ADR-0119 Decision 5 for the admission manager. It amends ADR-0030 (the drain beside `orch pause --all`), ADR-0117 (the change-slot rules move into the manager, unchanged) and ADR-0046 (the resource checks move into the manager, unchanged). Add an amendment note linking ADR-0138 under each amended decision.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0138` and the areas `architecture`, `dispatch` and `admission`.
  - `docs/security/security-requirements.md`: index lines for REQ-642 to REQ-647 as `admission: <requirement name>`, and a mapping paragraph like the one of ADR-0133. Explain why no risk is added: the drain is refused inside an agent run like `orch pause`, its reason is cleaned and shown as data, and the manager decides from state, config and readings, never from ticket text.
  - Files: `docs/adr/0138-admission-manager.md`, `docs/adr/0030-short-commands-and-manual-pause.md`, `docs/adr/0117-work-limits.md`, `docs/adr/0046-parallel-dispatch.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Types and rules

- [ ] 2.1 Add the core types and the manager (REQ-642, REQ-643, REQ-644; design Decisions 1, 2, 4, 5 and 7).
  - `core/admission.py` (new): `AdmissionClass`, `CLASS_OF` (total over `UnitKind`), `StartRequest`, `Refusal`, `ResourceNeed`, `ResourceLimits` and `Readings` as frozen dataclasses, standard library only.
  - `services/admission.py` (new): `AdmissionFacts` and `AdmissionManager` with `hold`, `decide`, `room`, `grant` and `resource`, with today's codes and texts from `loop.dispatchable`, `loop.dispatch_order`, `slots.may_plan`, `slots.grant`, `pipeline._slot_wait` and `pool.Admission._reason`. `change_merge_priority` and the rank key move here. Nothing calls the manager yet.
  - `tests/unit/test_architecture_parity.py`: `admission_class` reads `CLASS_OF`, and the xfail marker of `test_every_unit_kind_counts_in_admission` is removed.
  - Files: `src/beads_orch/core/admission.py`, `src/beads_orch/services/admission.py`, `tests/unit/test_admission.py` (new), `tests/unit/test_architecture_parity.py`, `tests/unit/test_core_vocabulary.py`.
  - Verify (unit, plain facts): each scenario of REQ-642, REQ-643 and REQ-644 as `test_req642_…`, `test_req643_…` and `test_req644_…`. Also: the `decide` order (drain before provider pause before change slot), expedite over the change slot, `room` with a merging ticket (REQ-576) and with `wip_limit = 0`, the grant order `(priority, since, key)`, and the drain rules of Decision 7 for each `AdmissionClass`. The parity row passes for every kind.
  - Gate: `python -m pytest -q tests/unit/test_admission.py tests/unit/test_architecture_parity.py tests/unit/test_core_vocabulary.py tests/unit/test_import_boundaries.py`

## 3. Facts and drain state

- [ ] 3.1 Build the facts and the drain state in `app/admission.py` (REQ-642, REQ-646; design Decisions 3, 7 and 8).
  - `app/admission.py` (new):
    - `facts(s, now, *, read_tickets=False)`: the pauses, the schedule hold, the drain, the slot units and waiting units per repo (the enumeration of `slots.units`, `slots.waiting`, `slots.in_flight_of` and `slots.plan_name`, moved), `wip_limit` with a lazy WIP count (the count of `flow.wip_count`, moved) and the expedite marks;
    - `drain_entry(s)`, which returns a well-formed drain or None and logs a malformed one once, `set_drain(s, by, reason)`, `clear_drain(s)` and `drain_progress(s, facts, jobs_running)`, which returns the started units left and writes or clears `complete`;
    - `manager()` and the feature registration `drain` (commands `drain`, `undrain`; docs `docs/guide/how/drain.md, docs/reference/cli.md`; `default_on=True`).
  - `hooks.py`: add `beads_orch.app.admission` to `BUILTIN_FEATURE_MODULES` (project decision of 2026-11-05, ADR-0095 Decision 5); the PR says so.
  - Files: `src/beads_orch/app/admission.py`, `src/beads_orch/hooks.py`, `tests/unit/test_app_admission.py` (new).
  - Verify (unit, stubbed state and `bd` lookups): the facts equal the counts of `slots` and `flow.wip_count` on the fixtures of `tests/unit/test_slots.py` and `tests/unit/test_flow.py`; no open rows are read while no stage-4 ticket asks for room; a malformed drain is logged once and treated as absent; `drain_progress` counts each kind of started unit of Decision 8.
  - Gate: `python -m pytest -q tests/unit/test_app_admission.py tests/unit/test_import_boundaries.py tests/unit/test_feature_registry.py`

## 4. Switch the callers and remove the old paths

- [ ] 4.1 Move the dispatch, the run loop's holds and the read model onto the manager (REQ-642, REQ-645, REQ-616; design Decisions 2, 3 and 9).
  - `loop.py`: `dispatchable` calls `decide` at the place of today's provider check and drops its own provider and change-slot checks; `order_ready` and `dispatch_order` take the room from `room` (the inner `free()` is removed, the hold line and its log-once memo stay); `run` asks `hold` for `tickets`, `merges`, `pipeline` and `summary`.
  - `flow.py`: `wip_count` and `Wip` are removed.
  - `app/readmodel.py`, `services/readmodel.py`: build from `app.admission.facts`; the waiting reason order of REQ-616 as modified.
  - `graph.py`: `dispatch_order` keeps its call.
  - Tests that patch `flow.wip_count` or read `wip_limit` patch the facts instead and keep their assertions.
  - Files: `src/beads_orch/loop.py`, `src/beads_orch/flow.py`, `src/beads_orch/app/readmodel.py`, `src/beads_orch/services/readmodel.py`, `tests/unit/test_flow.py`, `tests/unit/test_dispatch_hold.py`, `tests/unit/test_dispatch_refusal.py`, `tests/unit/test_req_flow_order.py`, `tests/unit/test_readmodel.py`, `tests/unit/test_readmodel_boundary.py`, `tests/unit/test_graph_cli.py`, `tests/unit/test_bd_gc.py`, `tests/unit/test_state.py`, `tests/integration/test_wip_hold.py`, `tests/integration/test_readmodel_build.py`, `tests/integration/test_readmodel_readonly.py`, `tests/integration/test_dispatch_refusal.py`, `tests/integration/test_manual_pause.py`, `tests/integration/test_req_question_triage_flow.py`.
  - Verify: unit and integration (fake `bd`): the listed tests pass with their assertions; the modified REQ-616 scenarios as `test_req616_…`; "Same starts as before" of REQ-642 as `test_req642_…` on the fixtures of `tests/integration/test_wip_hold.py`. e2e: `tests/e2e/test_req_wip_limit.py`, `tests/e2e/test_req_flow_order.py`, `tests/e2e/test_req_pause_loop.py`, `tests/e2e/test_req_provider_pause.py`, `tests/e2e/test_req_unpause.py` and `tests/e2e/test_dispatch_refusal_flow.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_flow.py tests/unit/test_dispatch_hold.py tests/unit/test_dispatch_refusal.py tests/unit/test_req_flow_order.py tests/unit/test_readmodel.py tests/unit/test_readmodel_boundary.py tests/unit/test_graph_cli.py tests/unit/test_bd_gc.py tests/unit/test_state.py tests/integration/test_wip_hold.py tests/integration/test_readmodel_build.py tests/integration/test_readmodel_readonly.py tests/integration/test_dispatch_refusal.py tests/integration/test_manual_pause.py tests/integration/test_req_question_triage_flow.py tests/integration/test_queue_cli.py tests/e2e/test_req_wip_limit.py tests/e2e/test_req_flow_order.py tests/e2e/test_req_pause_loop.py tests/e2e/test_req_provider_pause.py tests/e2e/test_req_unpause.py tests/e2e/test_dispatch_refusal_flow.py`

- [ ] 4.2 Move the pipeline, the bug batch apply and `orch pipeline` onto the manager, and remove `slots.py` (REQ-642, REQ-645; design Decisions 3 and 9).
  - `pipeline.py`: `_early_start`, `_propose_gate`, `_slot_wait` and `_grant_slots` ask `decide` and `grant`; they read no `max_changes`.
  - `candidates.py`: `_apply_bug_batch` asks `decide` for a new slot.
  - `cli.py`: `orch status` (`Changes in flight:`) and `orch pipeline` take the units and the limit from the facts.
  - `gitops.py`: `change_merge_priority` is re-exported from `services/admission.py`.
  - `slots.py` is removed; `tests/unit/test_slots.py` moves to `tests/unit/test_app_admission.py` and `tests/unit/test_admission.py` with its assertions.
  - Files: `src/beads_orch/pipeline.py`, `src/beads_orch/candidates.py`, `src/beads_orch/cli.py`, `src/beads_orch/gitops.py`, `src/beads_orch/slots.py` (removed), `tests/unit/test_slots.py` (moved), `tests/unit/test_pipeline_parallel.py`, `tests/unit/test_pipeline_state.py`, `tests/unit/frozen_pipeline.py`, `tests/integration/test_candidates_apply.py`, `tests/integration/test_status_pipeline.py`, `tests/integration/test_pipeline_cli.py`.
  - Verify: unit and integration (fake `bd`): every moved assertion of `test_slots.py` passes; the change-slot scenarios of `openspec/specs/change-slots/spec.md` pass unchanged. e2e: `tests/e2e/test_bug_batches.py`, `tests/e2e/test_pipeline_parallel.py`, `tests/e2e/test_pipeline_propose.py`, `tests/e2e/test_replan_mini_change.py` and `tests/e2e/test_pipeline_flow.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_admission.py tests/unit/test_app_admission.py tests/unit/test_pipeline_parallel.py tests/unit/test_pipeline_state.py tests/integration/test_candidates_apply.py tests/integration/test_status_pipeline.py tests/integration/test_pipeline_cli.py tests/e2e/test_bug_batches.py tests/e2e/test_pipeline_parallel.py tests/e2e/test_pipeline_propose.py tests/e2e/test_replan_mini_change.py tests/e2e/test_pipeline_flow.py`

- [ ] 4.3 Move the resource admission onto the manager (REQ-644, REQ-645; design Decision 5).
  - `pool.py`: `Admission.admit` calls `resource` for each waiting start; `_reason` is removed; `Need` and `Readings` become names of the core types; the RSS headroom stays in the pool and is passed in the running starts.
  - Files: `src/beads_orch/pool.py`, `src/beads_orch/gitops.py` (only if `pool_need` must name the core type), `tests/unit/test_pool.py`, `tests/unit/test_pool_jobs.py`, `tests/integration/test_pool_loop.py`.
  - Verify: unit: each reason text of today's `_reason` from the manager, and the `parallel-dispatch` scenarios "Second gate waits" and "Tool limit"; integration (threads): the parking tests of `test_pool_loop.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_pool.py tests/unit/test_pool_jobs.py tests/unit/test_admission.py tests/integration/test_pool_loop.py tests/integration/test_snapshot_slots.py`

## 5. Drain

- [ ] 5.1 Add `orch drain` and `orch undrain` and apply the drain (REQ-646, REQ-647; design Decisions 7 and 8).
  - `cli.py`: the commands `drain [--reason TEXT]` and `undrain`, both in `REFUSED_IN_AGENT_RUN`; `orch status` prints the drain line of REQ-647 first among the holds; `orch queue --all` shows the reason `drain`.
  - `loop.py`: logs `drain: started` once, calls `drain_progress` each pass and logs `drain complete: nothing started remains` once; `_rank_triggers` asks `decide` for a new ranking.
  - `pipeline.py`: `_start_condition` and `_early_start` begin no run, and `_propose` (before a proposal exists) and `_plan` wait with `waiting: drain`.
  - `candidates.py`: a new bug batch is not applied while drained.
  - Files: `src/beads_orch/cli.py`, `src/beads_orch/loop.py`, `src/beads_orch/pipeline.py`, `src/beads_orch/candidates.py`, `tests/integration/test_drain.py` (new), `tests/e2e/test_drain_flow.py` (new).
  - Verify:
    - integration (fake `bd`): each scenario of REQ-646 and REQ-647 that needs no loop as `test_req646_…` and `test_req647_…`: the state written by `orch drain`, `orch undrain`, the refusal inside an agent run, the `orch status` lines and the `orch queue --all` reason;
    - e2e (fake agent): "Reviews and merges continue", "Planned change finishes" and "Drained" in one flow;
    - the existing `tests/integration/test_manual_pause.py` and `tests/e2e/test_req_unpause.py` pass unchanged.
  - Gate: `python -m pytest -q tests/integration/test_drain.py tests/e2e/test_drain_flow.py tests/integration/test_manual_pause.py tests/e2e/test_req_unpause.py tests/integration/test_queue_cli.py tests/integration/test_req_status_text.py`

## 6. Boundary check

- [ ] 6.1 The AST guard against a second limit path (REQ-645; design Decision 9).
  - `tests/unit/test_admission_boundary.py` (new) scans `src/beads_orch`:
    - reads of `wip_limit` or `max_changes` only in `app/admission.py`, `config.py`, `confkeys.py` and `doctor.py`;
    - comparisons against `max_gates` only in `services/admission.py`;
    - no module `slots`, no function `wip_count`, no method `_reason` in `pool`.
  - Files: `tests/unit/test_admission_boundary.py`.
  - Verify (unit): "Second path found" on a snippet, and "Clean tree", as `test_req645_…`.
  - Gate: `python -m pytest -q tests/unit/test_admission_boundary.py tests/unit/test_import_boundaries.py`

## 7. Docs

- [ ] 7.1 Update the architecture pages and the guide, and add the fragments.
  - `docs/architecture.md`: add `core/admission.py`, `services/admission.py` and `app/admission.py` to the module map and remove `slots.py`. Describe the five questions of the manager and the drain.
  - `docs/architecture-target.md`: D1 is done with a link to ADR-0138.
  - `docs/guide/how/drain.md` (new, the mechanism-guide layout): what the drain does, when it acts, what you see, what you can decide (`orch drain`, `orch undrain`), details (ADR-0138, the spec `admission`). Link it from `docs/guide/how/pauses.md` (how a drain differs from `orch pause --all`), `docs/guide/how/dispatch-order.md` and the Pauses item of `docs/guide/operations.md`; `docs/index.md` picks the page up by its glob.
  - `docs/extending.md`: the paragraph on `orch pause` and `orch unpause` names `orch drain` and `orch undrain` and the state field `drain`.
  - `changelog.d/+beads-orch-uyhw.feature.md`: `orch drain` and `orch undrain`.
  - `changelog.d/+beads-orch-uyhw.changed.md`: one admission manager decides every work limit; a ticket with two reasons can now be listed with `change-slot` in `orch queue --all`.
  - Files: `docs/architecture.md`, `docs/architecture-target.md`, `docs/guide/how/drain.md`, `docs/guide/how/pauses.md`, `docs/guide/how/dispatch-order.md`, `docs/guide/operations.md`, `docs/extending.md`, `changelog.d/+beads-orch-uyhw.feature.md`, `changelog.d/+beads-orch-uyhw.changed.md`.
  - Verify (unit): the docs-site, docs-reference and mechanism-guide tests pass with the feature `drain` covered, and `towncrier build --draft --version 0.0.0` shows both fragments.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_reference.py tests/unit/test_mechanism_guide.py tests/unit/test_extending.py && towncrier build --draft --version 0.0.0`

## 8. Integration

- [ ] 8.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate admission-manager --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate admission-manager --strict`

## Workflow follow-up

- At the first drain after the release, check in the dispatcher log that `drain complete: nothing started remains` comes after the last merge of that drain, that no stage-4 ticket started between `drain: started` and `orch undrain`, and that reviews and merges ran in between. Report the times.
- Over the first week after the release, compare the `orch queue --all` reasons with the loop's starts: report every ticket that the queue listed as waiting while the loop started it, or the other way round. Any case is a bug.
- Over the first week, count the passes in the dispatcher log and the `bd` calls per pass (`bd-calls` lines) and compare them with the week before. The change claims no saving; a rise is a bug of design Decision 3.
