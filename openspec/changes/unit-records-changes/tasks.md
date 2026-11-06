# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-608 to REQ-613;
- ADR number ADR-0131.

Where the tests go:
- **Unit:** these run in-process:
  - the record types and their states;
  - `StateChanges` on an in-memory state dict: kinds, read, write, stale write, malformed fields, older entries;
  - the `version` merge of `specs` entries on a temporary `state.json`;
  - the extended AST boundary test.
- **Integration:** the existing tests of the moved callers, through the fake `bd` and temporary git repos. They keep their fixtures in the stored layout. A test that calls a lookup whose return type changes (`change_of`, `replan_record_of`, `held_change`, `resolution_of`, `change_epic`) reads the record instead and still checks the same thing.
- **e2e:** no new test. The existing change-integration, mini-change, change-merge and plan-coverage e2e tests pass.

No test may call a real model or a real `bd`. No existing test is weakened or removed. Requirement tests are named `test_req<n>_…`.

The tasks of section 3 run in order: each one changes signatures that the next one uses. Task 3.1 depends on 2.2, and task 4.1 depends on every task of section 3.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0131-unit-records-changes.md` and the security index.
  - The ADR records:
    - design Decisions 1–7 with their rejected alternatives, the invariants, the risks and the migration;
    - the facts of the proposal's Why: the user's approval on 2026-11-05, three key forms, 46 raw section accesses in 10 modules and 23 functions that take a record dict, and no explicit state and no version;
    - that no saving is claimed;
    - the candidate `beads-orch-xnby`, REQ-608 to REQ-613 and the capability `unit-records`.
  - It implements ADR-0119 Decision 5 for the Change, MiniChange, BugBatch, Archive and Resolution units and builds on ADR-0124. Add a note under ADR-0119 Decision 5 in `docs/adr/0119-target-architecture.md` that links ADR-0131.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0131` and the areas `architecture`, `state` and `changes`.
  - `docs/security/security-requirements.md`: index lines for REQ-608 to REQ-613, as `unit-records: <requirement name>`. No risk is added: the records hold only data orch already stores, and the branch guards keep their rules (design "Invariants").
  - Files: `docs/adr/0131-unit-records-changes.md`, `docs/adr/0119-target-architecture.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Records and the repository

- [ ] 2.1 The record types and states (REQ-608, REQ-609, design Decisions 1–3).
  - `core/units.py`:
    - the types: `ChangeRecord`, `MiniChangeRecord`, `BugBatchRecord`, `ArchiveRecord` and `ResolutionRecord` over a frozen base;
    - the enums `ChangeState`, `ResolutionState` and `ArchiveState`;
    - the derived `state` with the order of Decision 2;
    - the transition methods of Decision 2;
    - `evolve`, `key` and `to_unit` (with the derived state).

    A transition never refuses (Decision 3). An unknown field name passed to `evolve` raises `TypeError`.
  - Files: `src/beads_orch/core/units.py`, `tests/unit/test_core_vocabulary.py`.
  - Verify (unit):
    - "State from stored fields" as `test_req609_…` at type level, parametrized over every row of the state order;
    - every transition sets the fields Decision 2 names;
    - the records are frozen and `to_unit` gives kind, ref, version and the derived state;
    - the existing tests of `test_core_vocabulary.py`, `test_import_boundaries.py` and `test_architecture_parity.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_core_vocabulary.py tests/unit/test_import_boundaries.py tests/unit/test_architecture_parity.py`

- [ ] 2.2 The repository and its Protocol (REQ-608, REQ-610, REQ-611, design Decisions 4 and 6).
  - `ports/units.py`: the Protocol `ChangeRepository` with `get`, `put` and `changes`, and the type `ChangeUnit`.
  - `store/_fields.py` (new): the typed field reader and its log-once set, moved from `store/tickets.py`. `store/tickets.py` uses it, and its log line and behaviour stay the same.
  - `store/changes.py` (new): `StateChanges(s)` and `changes(s)`, as in Decision 4:
    - the kind comes from the key form and `format`;
    - `done` and `integration` are read as Decision 6 says;
    - every changed field is written in its stored form, held unchanged fields keep their form, and a list-form `tickets` is stored as a mapping;
    - `version` and `schema` are written, and a stale `put` is refused.

    Module-level imports: only `core`, `ports`, `config` and `util`.
  - `state.py`: no change expected. `_merge_fields` already merges `version` in `specs`. A test pins this.
  - Files: `src/beads_orch/ports/units.py`, `src/beads_orch/store/_fields.py`, `src/beads_orch/store/changes.py`, `src/beads_orch/store/tickets.py`, `tests/unit/test_change_store.py` (new), `tests/unit/test_state.py`.
  - Verify (unit, in-memory state dict and a temporary `C.state_file`):
    - "Kind from key and format", "Unknown field kept" and "Malformed field" as `test_req608_…`;
    - "Write advances the version", "Stale write refused" and "Parallel saves count both writes" as `test_req610_…`, the last one with two loaded copies and `save_state`;
    - "State of an older orch" and "Integration branch never dropped" as `test_req611_…`, with a `state.json` fixture in today's layout;
    - the existing tests of `tests/unit/test_ticket_store.py` and `tests/unit/test_state.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_change_store.py tests/unit/test_ticket_store.py tests/unit/test_state.py tests/unit/test_core_vocabulary.py tests/unit/test_import_boundaries.py`

## 3. Move the callers

- [ ] 3.1 Move `gitops.py` and the callers of its lookups (REQ-609, REQ-610, REQ-612, design Decisions 4 and 5).
  - `gitops.py`:
    - `change_of`, `replan_record_of`, `held_change`, `resolution_of` and `change_epic` return a record or `None`;
    - these functions take a record, write through `put` and return the next record: `ensure_integration`, `sync_integration`, `_end_episode`, `_create_resolution`, `check_changes`, `integration_branch`, `merge_priority`, `_hand_written`, `_merge_change`, `_finish_change_merge`, `_test_budget`, `_finish_replan`, `finish_closed_replans` and `open_replan_change`;
    - `movable` and the `allowed` callback of `sync_integration` read the current record with `get` (REQ-612);
    - `ticket_base`, `ticket_worktree` and `approval_branch` read the record.
  - The callers of the changed signatures in `specs.py` (`merge_priority`, the change merge), `loop.py` (the holds, the conflict and slot lines) and `kinds.py` (`_threat_change`, the change epic) move with this task. The other code of `specs.py` follows in 3.2.
  - Files:
    - source: `src/beads_orch/gitops.py`, `src/beads_orch/specs.py`, `src/beads_orch/loop.py`, `src/beads_orch/kinds.py`;
    - tests: `tests/unit/test_change_of.py`, `tests/unit/test_held_change_question.py`, `tests/unit/test_replan_mini_change.py`, `tests/unit/test_gitops.py`, `tests/integration/test_gitops.py`, `tests/integration/test_req_change_integration_names.py`, `tests/integration/test_req_change_integration_sync.py`, `tests/integration/test_req_integration_conflicts.py`, `tests/integration/test_req_replan_mini_change_edges.py`, `tests/integration/test_change_merge.py`, `tests/integration/test_test_budget.py`, `tests/integration/test_req_approval_head.py`, `tests/integration/test_req_threat_tickets_to_change.py`, `tests/integration/test_decisions_merge.py`.
  - Verify (integration, fake `bd`, temporary git repos):
    - "Fallback to the human" and "Change merge finished" as `test_req609_…`, extending `test_req_integration_conflicts.py` and `test_change_merge.py`;
    - "Done change not movable" and "Write seen by the guard" as `test_req612_…`, extending `test_req_change_integration_sync.py`;
    - the existing tests of the listed files pass, with every assertion kept.
  - Gate: `python -m pytest -q tests/unit/test_change_of.py tests/unit/test_held_change_question.py tests/unit/test_replan_mini_change.py tests/unit/test_gitops.py tests/integration/test_gitops.py tests/integration/test_req_change_integration_names.py tests/integration/test_req_change_integration_sync.py tests/integration/test_req_integration_conflicts.py tests/integration/test_req_replan_mini_change_edges.py tests/integration/test_change_merge.py tests/integration/test_test_budget.py tests/integration/test_req_approval_head.py tests/integration/test_req_threat_tickets_to_change.py tests/integration/test_decisions_merge.py`

- [ ] 3.2 Move `specs.py` (REQ-609, REQ-610, design Decision 5).
  - `plan_change` and `record_plan` create and reopen records through `put` (`reopened`).
  - `record` reads through `get`.
  - In `sync_specs`, `_finish`, `_change_merge` and `_late_children`:
    - the open plan, the `waiting_for` list and the archive ticket go through the transitions;
    - the change merge `put`s `merge_pending()` before `gitops.merge_or_hold`;
    - the adoption of an existing archive ticket keeps its log line.

    The functions that took a record dict take a record: `has_no_folder`, `changed_since`, `delta`, `_delta_section`, `recorded_tasks` and `known_ids`.
  - Files: `src/beads_orch/specs.py`, `tests/unit/test_specs.py`, `tests/unit/test_specs_plan.py`, `tests/e2e/test_openspec.py`, `tests/e2e/test_req_plan_coverage.py`.
  - Verify:
    - unit: the existing tests of `test_specs.py` and `test_specs_plan.py` pass, with their fixtures in the stored layout;
    - e2e: `test_openspec.py` (archive ticket, change archived) and `test_req_plan_coverage.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_specs.py tests/unit/test_specs_plan.py tests/e2e/test_openspec.py tests/e2e/test_req_plan_coverage.py tests/e2e/test_req_change_merge.py`

- [ ] 3.3 Move `slots.py`, `candidates.py` and `pipeline.py` (REQ-609, REQ-610).
  - `slots.py`: `_records`, `_since`, `_merged`, `_record_ids`, `_bug_priority` and `grant` work on `BugBatchRecord` and `MiniChangeRecord`. The grant writes `slot_granted()`.
  - `candidates.py`: `_apply_bug_batch` creates or extends the bug batch through `put`, with `waiting-slot` when every slot is taken, and keeps its `save_state` before the Beads writes. `_live_bug_member`, `planned_ids`, the epic uniqueness check and the other readers read through `changes()`.
  - `pipeline.py`: its five section reads go through `get`. `_plan` adds the bugs of a change batch to an existing record through `put`.
  - Files: `src/beads_orch/slots.py`, `src/beads_orch/candidates.py`, `src/beads_orch/pipeline.py`, `tests/unit/test_slots.py`, `tests/unit/test_candidates_input.py`, `tests/unit/test_pipeline_parallel.py`, `tests/unit/test_pipeline_state.py`, `tests/unit/test_pipeline_batch.py`, `tests/integration/test_candidates_apply.py`, `tests/integration/test_pipeline_follow_up.py`.
  - Verify:
    - unit: "Bug batch waits for a slot" as `test_req609_…`, extending `test_slots.py`;
    - the existing tests of the listed files pass;
    - e2e: `tests/e2e/test_pipeline_parallel.py` passes unchanged.
  - Gate: `python -m pytest -q tests/unit/test_slots.py tests/unit/test_candidates_input.py tests/unit/test_pipeline_parallel.py tests/unit/test_pipeline_state.py tests/unit/test_pipeline_batch.py tests/integration/test_candidates_apply.py tests/integration/test_pipeline_follow_up.py tests/e2e/test_pipeline_parallel.py`

- [ ] 3.4 Move the readers `flow.py`, `graph.py`, `cli.py` and `loop.py` (REQ-610).
  - `flow.py`: `trees`, `in_tree` and `prune` read records. `prune` takes the change repository instead of the section dict.
  - `graph.py`: its three section reads go through `changes()` and `get`.
  - `cli.py`: the change lines of `orch status` read the record states.
  - `loop.py`: `done_keys` and the `flow.prune` call go through the repository.
  - Output and log lines stay byte for byte the same.
  - Files: `src/beads_orch/flow.py`, `src/beads_orch/graph.py`, `src/beads_orch/cli.py`, `src/beads_orch/loop.py`, `tests/unit/test_flow.py`, `tests/unit/test_req_flow_order.py`, `tests/unit/test_graph.py`, `tests/unit/test_graph_relations.py`, `tests/unit/test_status_listing.py`.
  - Verify:
    - unit and integration: the existing tests of the listed files and `tests/integration/test_status_pipeline.py` pass unchanged;
    - e2e: `tests/e2e/test_status_changes.py`, `tests/e2e/test_flow_change_integration.py` and `tests/e2e/test_replan_mini_change.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_flow.py tests/unit/test_req_flow_order.py tests/unit/test_graph.py tests/unit/test_graph_relations.py tests/unit/test_status_listing.py tests/integration/test_status_pipeline.py tests/e2e/test_status_changes.py tests/e2e/test_flow_change_integration.py tests/e2e/test_replan_mini_change.py`

## 4. Remove the old path

- [ ] 4.1 Extend the boundary test (REQ-613, design Decision 7).
  - `tests/unit/test_ticket_store_boundary.py`: the check runs once per section group, the C1 group with its exemptions unchanged and the `specs` group with `state.py` and `store/changes.py` exempt. Every C1 test keeps what it checks.
  - Remove any `specs` access the check still finds in `src/beads_orch`.
  - Files: `tests/unit/test_ticket_store_boundary.py`, any module of `src/beads_orch` the check names.
  - Verify (unit):
    - every scenario of REQ-613 as `test_req613_…`: the check on the tree, plus snippets for "Raw access found" and "Folder names allowed";
    - the REQ-592 tests pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_ticket_store_boundary.py tests/unit/test_change_store.py tests/unit/test_ticket_store.py tests/unit/test_import_boundaries.py`

## 5. Docs and changelog

- [ ] 5.1 Update the docs and the changelog.
  - `docs/architecture.md`:
    - the module map lists `store/changes.py` and `store/_fields.py`, and `core/units.py` with its new types;
    - the `specs` rows of the state table name `version` and `schema` and say that change-level state is read and written only through `store/changes.py`;
    - the descriptions of `gitops`, `specs`, `slots` and `flow` say that their lookups return records.
  - `docs/architecture-target.md`: step C2 is done; link ADR-0131.
  - No guide page or feature registration changes: no key, command, prompt or user-visible mechanism is added (proposer rule 7).
  - Fragment: `changelog.d/+beads-orch-xnby.changed.md`. It says that change, bug-batch and mini-change state in `state.json` is read and written through typed records with explicit states, that each written entry gains `version` and `schema`, and that an older orch keeps them.
  - Files: `docs/architecture.md`, `docs/architecture-target.md`, `changelog.d/+beads-orch-xnby.changed.md`.
  - Verify (unit): the docs-site and mechanism-guide tests pass, and `towncrier build --draft --version 0.0.0` lists the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_mechanism_guide.py && towncrier build --draft --version 0.0.0`

## 6. Integration

- [ ] 6.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate unit-records-changes --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate unit-records-changes --strict`

## Workflow follow-up

- After the release, compare the size in bytes of beads-orch's `state.json` and of its `specs` section with the last size before the release, on three days. Report both numbers and the share of `specs` entries that carry `version`.
- Over the first two weeks, count the log lines `state: <key> <field> malformed` for `specs` keys and report them. File a bug for each one that no hand edit of `state.json` explains.
- Check that no `StaleRecord` appeared in the dispatcher log or in a failed attempt. File a bug for each one.
- Compare the `orch status` change lines of one day before and one day after the release for the same open changes. File a bug for any difference.
