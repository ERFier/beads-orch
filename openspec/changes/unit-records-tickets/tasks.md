# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-587 to REQ-592;
- ADR number ADR-0124.

Where the tests go:
- **Unit:** the record types, `StateTickets` on an in-memory state dict (create, read, write, stale write, index, reviews, pending reviews, malformed fields, older entries), the `version` merge of `save_state` on a temporary `state.json`, and the AST boundary test. All of these run in-process.
- **Integration:** the existing tests of the moved callers, through the fake `bd` and temporary git repos. They move from `tstate` to the repository and still check the same thing. One new test shows the Beads record after a write through the repository.
- **e2e:** no new test. `tests/e2e/test_flow.py` (it covers the review adoption after a killed run) passes with its two `tstate` sites moved.

No test may call a real model or a real `bd`. No existing test is weakened or removed. A test that compares a whole ticket entry adds `version` and `schema` or compares through the repository, and still checks the same fields. Requirement tests are named `test_req<n>_…`.

Tasks 3.x depend on 2.2. Task 4.1 depends on every task of section 3.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0124-unit-records-tickets.md` and the security index.
  - The ADR records:
    - design Decisions 1–8 with their rejected alternatives, the invariants, the risks and the migration;
    - the facts of the proposal's Why (the user's approval on 2026-11-05, 41 `tstate` call sites and 53 raw section accesses in `src`, no version);
    - that no saving is claimed;
    - the candidate `beads-orch-td2a`, REQ-587 to REQ-592 and the capability `unit-records`.
  - It implements ADR-0119 Decision 5 for the Ticket and Review units. Add a note under that decision in `docs/adr/0119-target-architecture.md` that links ADR-0124.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0124` and the areas `architecture`, `state` and `reviews`.
  - `docs/security/security-requirements.md`: index lines for REQ-587 to REQ-592, as `unit-records: <requirement name>`. No risk is added: the records hold only data orch already stores, and `branch` keeps its ref check (design "Invariants").
  - Files: `docs/adr/0124-unit-records-tickets.md`, `docs/adr/0119-target-architecture.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Records and the repository

- [ ] 2.1 The record types (REQ-587, design Decisions 1, 3 and 7).
  - `core/units.py`: `TicketRecord`, `ReviewRecord`, `PendingReview` and `StaleRecord` as in design Decision 1. Each record has `evolve(**fields)`, `noted(*lines)` and `to_unit()` (state `recorded`). An unknown field name passed to `evolve` raises `TypeError`. The defaults equal today's `tstate` defaults.
  - Files: `src/beads_orch/core/units.py`, `tests/unit/test_core_vocabulary.py`.
  - Verify (unit): "Known fields typed" as `test_req587_…` at type level (frozen, defaults, `evolve` advances the version by one, `noted` appends, `to_unit` gives kind, ref, version and state `recorded`); the existing tests of `test_core_vocabulary.py`, `test_import_boundaries.py` and `test_architecture_parity.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_core_vocabulary.py tests/unit/test_import_boundaries.py tests/unit/test_architecture_parity.py`

- [ ] 2.2 The repository and its Protocol (REQ-587 to REQ-591, design Decisions 2, 4, 5 and 7).
  - `ports/units.py` (new): the Protocol `TicketRepository` with `ticket`, `get`, `put`, `tickets`, `db_of`, `review`, `link_review`, `unlink_review`, `reviews_of`, `pending_review`, `set_pending_review` and `clear_pending_review`.
  - `store/tickets.py` (new): `StateTickets(s)` implements it over the four sections of the pass's state, and `tickets(s)` builds it. It reads each known field with its type (Decision 7, log once per key and field per process), writes `version` and `schema`, and refuses a stale `put` with `StaleRecord`. Module-level imports: only `core`, `ports`, `config` and `util`.
  - `state.py`: `_merge_fields` merges `version` by advances (Decision 4). `tstate` stays until task 4.1.
  - Files: `src/beads_orch/ports/units.py`, `src/beads_orch/store/tickets.py`, `src/beads_orch/state.py`, `tests/unit/test_ticket_store.py` (new), `tests/unit/test_state.py`.
  - Verify (unit, in-memory state dict and a temporary `C.state_file`):
    - "Unknown field kept" and "Malformed field" as `test_req587_…`;
    - "Missing ticket created" and "Read without creating" as `test_req588_…`;
    - every scenario of REQ-589 as `test_req589_…` ("Parallel saves count both writes" with two loaded copies and `save_state`);
    - "State of an older orch" as `test_req590_…`, with a `state.json` fixture in today's layout;
    - `link_review`, `review`, `unlink_review`, `reviews_of` and the pending request round trip, as `test_req591_…` at store level;
    - the existing tests of `tests/unit/test_state.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_ticket_store.py tests/unit/test_state.py tests/unit/test_core_vocabulary.py tests/unit/test_import_boundaries.py`

## 3. Move the callers

- [ ] 3.1 Move the Beads orch record onto the repository (REQ-588, REQ-590, design Decision 8).
  - `shared.py`: `adopt` builds the adopted record with `evolve` and writes it with `put`, under the same checks; `write` and `migrate` read the entries through `tickets(s)`. `record_of`, `parse`, `SHARED_FIELDS` and the record format stay unchanged, so `version` and `schema` are never written to Beads.
  - `beads.py`: `db_of` reads through `db_of` of the repository.
  - Files: `src/beads_orch/shared.py`, `src/beads_orch/beads.py`, `tests/unit/test_shared.py`, `tests/unit/test_shared_failure.py`, `tests/integration/test_req_shared_record.py`, `tests/integration/test_review_record.py`.
  - Verify:
    - integration (fake `bd`): "Attempt recorded in Beads" as `test_req588_…` and "Beads record unchanged" as `test_req590_…`, extending `test_req_shared_record.py`;
    - the existing tests of the listed files pass, with their `tstate` sites moved to the repository.
  - Gate: `python -m pytest -q tests/unit/test_shared.py tests/unit/test_shared_failure.py tests/integration/test_req_shared_record.py tests/integration/test_review_record.py tests/unit/test_ticket_store.py`

- [ ] 3.2 Move `kinds.py` (REQ-588, REQ-591, design Decisions 5 and 8).
  - Replace the 15 `tstate` calls and the raw `reviews` and `pending_reviews` accesses by the repository. `note_run` takes and returns a `TicketRecord`. `process_review` uses `review`, then the Beads fallback, then `link_review`. The review request keeps its order of saves around `bd create`.
  - Files: `src/beads_orch/kinds.py`, the tests in `tests/unit` and `tests/integration` that call `tstate` for `kinds` paths (`tests/unit/test_loop_ticket_job.py`, `tests/integration/test_req_approval_seen_labels.py`, `tests/integration/test_review_record.py`, `tests/integration/test_release_flag.py`, `tests/integration/test_prompt_show_cli.py`).
  - Verify:
    - integration (fake `bd`, temporary git repos): "Review linked" and "Mapping from Beads" as `test_req591_…`, extending `tests/integration/test_review_record.py`;
    - the existing tests of the listed files pass, with their `tstate` sites moved.
  - Gate: `python -m pytest -q tests/unit/test_loop_ticket_job.py tests/integration/test_req_approval_seen_labels.py tests/integration/test_review_record.py tests/integration/test_release_flag.py tests/integration/test_prompt_show_cli.py`

- [ ] 3.3 Move `gitops.py`, `decisions.py` and `archive.py` (REQ-588, design Decision 8).
  - Replace the 15 `tstate` calls and the raw section accesses in `gitops.py` by the repository; remove the re-export `gitops.tstate`. `review_trailers` takes a `TicketRecord`; `decisions.register_merged` takes a `TicketRecord`. `archive.py` uses the repository for its one `tstate` call.
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/decisions.py`, `src/beads_orch/archive.py`, `tests/unit/test_gitops.py`, `tests/unit/test_archive.py`, `tests/integration/test_gitops.py`, `tests/integration/test_req_merge_mechanics.py`, `tests/integration/test_change_merge.py`, `tests/integration/test_decisions_merge.py`, `tests/integration/test_gate_scope.py`, `tests/integration/test_gate_rules.py`, `tests/integration/test_req_shared_gate_failure.py`, `tests/integration/test_req_integration_conflicts.py`, `tests/integration/test_merge_queue_expedite.py`, `tests/integration/test_req_gate_profile_forged.py`.
  - Verify (integration, fake `bd`, temporary git repos): the existing tests of the listed files pass, with their `tstate` sites moved and every assertion kept.
  - Gate: `python -m pytest -q tests/unit/test_gitops.py tests/unit/test_archive.py tests/integration/test_gitops.py tests/integration/test_req_merge_mechanics.py tests/integration/test_change_merge.py tests/integration/test_decisions_merge.py tests/integration/test_gate_scope.py tests/integration/test_gate_rules.py tests/integration/test_req_shared_gate_failure.py tests/integration/test_req_integration_conflicts.py tests/integration/test_merge_queue_expedite.py tests/integration/test_req_gate_profile_forged.py`

- [ ] 3.4 Move `approval.py`, `reviewreq.py`, `pipeline.py` and `specs.py` (REQ-588, design Decision 8).
  - Replace their `tstate` calls and raw `tickets` accesses by the repository. The nested `approval`, `approval_summary`, `review_request` and `human_approval` values are written with `evolve`.
  - Files: `src/beads_orch/approval.py`, `src/beads_orch/reviewreq.py`, `src/beads_orch/pipeline.py`, `src/beads_orch/specs.py`, `tests/unit/test_reviewreq_approval.py`, `tests/unit/test_approval_seen.py`, `tests/integration/test_review_requests_sync.py`, `tests/integration/test_review_requests_security.py`, `tests/integration/test_review_requests_approval.py`, `tests/integration/test_req_approval_show.py`, `tests/integration/test_req_approval_head.py`.
  - Verify (unit and integration): the existing tests of the listed files and of `pipeline`/`specs` (`tests/unit/test_pipeline_state.py`, `tests/unit/test_specs.py`, `tests/integration/test_pipeline_cli.py`) pass, with their `tstate` sites moved.
  - Gate: `python -m pytest -q tests/unit/test_reviewreq_approval.py tests/unit/test_approval_seen.py tests/unit/test_pipeline_state.py tests/unit/test_specs.py tests/integration/test_pipeline_cli.py tests/integration/test_review_requests_sync.py tests/integration/test_review_requests_security.py tests/integration/test_review_requests_approval.py tests/integration/test_req_approval_show.py tests/integration/test_req_approval_head.py`

- [ ] 3.5 Move `loop.py`, `cli.py` and the readers `candidates.py`, `flow.py` and `graph.py` (REQ-588, REQ-591, design Decisions 2 and 5).
  - `loop.py`: the review recovery (`_orphan_reviews`, `_recover_review`) uses `reviews_of`, `pending_review`, `link_review` and `clear_pending_review` with today's order of saves; `_summarize_waiting` iterates `tickets()`; `_sync_one_review_request` copies and writes back `review_request` through repositories over `work` and `fresh`.
  - `cli.py`, `candidates.py`, `flow.py`, `graph.py`: read through `get`, `tickets()` and `review`.
  - Files: `src/beads_orch/loop.py`, `src/beads_orch/cli.py`, `src/beads_orch/candidates.py`, `src/beads_orch/flow.py`, `src/beads_orch/graph.py`, `tests/e2e/test_flow.py`, `tests/unit/test_prompt_show_security.py`.
  - Verify:
    - e2e: "Interrupted review adopted" is the existing adoption case of `tests/e2e/test_flow.py`; it passes with its two `tstate` sites moved, as `test_req591_…` only if it is renamed without changing what it checks;
    - the existing tests of `orch status`, `graph`, `flow show` and `candidates` pass unchanged.
  - Gate: `python -m pytest -q tests/e2e/test_flow.py tests/unit/test_prompt_show_security.py tests/unit/test_graph.py tests/unit/test_candidates_state.py tests/integration/test_interrupt_handler.py`

## 4. Remove the old path

- [ ] 4.1 Remove `tstate` and add the boundary test (REQ-592, design Decision 8).
  - `state.py`: remove `tstate`. Move every remaining `tstate` site in `tests` to the repository.
  - `tests/unit/test_ticket_store_boundary.py` (new): the AST check of design Decision 8 over every module of `src/beads_orch`.
  - Files: `src/beads_orch/state.py`, `tests/unit/test_ticket_store_boundary.py`, any test file that still calls `tstate`.
  - Verify (unit): every scenario of REQ-592 as `test_req592_…` (the check on the tree, plus snippets for "Raw access found" and "Change record member map allowed"); `grep -rn tstate src tests` finds nothing.
  - Gate: `python -m pytest -q tests/unit/test_ticket_store_boundary.py tests/unit/test_ticket_store.py tests/unit/test_state.py tests/unit/test_import_boundaries.py`

## 5. Docs and changelog

- [ ] 5.1 Update the docs and the changelog.
  - `docs/architecture.md`: `core/units.py`, `ports/units.py` and `store/tickets.py` in the module map; the state table names `version` and `schema` of a ticket entry and says that ticket and review state is read and written only through `store/tickets.py`; `tstate` is no longer named.
  - `docs/architecture-target.md`: step C1 is done; link ADR-0124.
  - No guide page or feature registration changes: no key, command, prompt or user-visible mechanism is added (proposer rule 7).
  - Fragment: `changelog.d/+beads-orch-td2a.changed.md` (ticket and review state in `state.json` is read and written through typed records; each written ticket entry gains `version` and `schema`; an older orch keeps them).
  - Files: `docs/architecture.md`, `docs/architecture-target.md`, `changelog.d/+beads-orch-td2a.changed.md`.
  - Verify (unit): the docs-site and mechanism-guide tests pass, and `towncrier build --draft --version 0.0.0` lists the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_mechanism_guide.py && towncrier build --draft --version 0.0.0`

## 6. Integration

- [ ] 6.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate unit-records-tickets --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate unit-records-tickets --strict`

## Workflow follow-up

- After the release, compare the size of beads-orch's `state.json` and of its `tickets` section in bytes with the last size before the release, on three days. Report both and the share of entries that carry `version`.
- Over the first two weeks, count the log lines `state: <key> <field> malformed` and report them. File a bug for each one that no hand edit of `state.json` explains.
- Check that no `StaleRecord` appeared in the dispatcher log or in a failed attempt; file a bug for each one.
