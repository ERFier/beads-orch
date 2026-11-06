# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-625 to REQ-631;
- ADR number ADR-0135.

Where the tests go:
- **Unit:** these run in-process:
  - the record and value types and their states;
  - `StateRuns` and `StateRanking` on an in-memory state dict: read, default, write, stale write, malformed fields, older entries, requests and triggers;
  - the `record_version` merge on a temporary `state.json`;
  - the extended AST boundary test.
- **Integration:** the existing tests of the moved callers, through the fake `bd` and temporary git repos. They keep their fixtures in the stored layout. A test that called `pipeline.entry` or `candidates.entry` reads the record instead and still checks the same thing.
- **e2e:** no new test. The existing pipeline, release-pipeline, ranking and restart e2e tests pass unchanged.

No test may call a real model or a real `bd`. No existing test is weakened or removed. Requirement tests are named `test_req<n>_…`.

The tasks of section 3 run in order: each one changes signatures that the next one uses. Task 3.1 depends on 2.2, and task 4.1 depends on every task of section 3.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0135-unit-records-runs.md` and the security index.
  - The ADR records:
    - design Decisions 1–7 with their rejected alternatives, the invariants, the risks and the migration;
    - the facts of the proposal's Why: the user's approval on 2026-11-05, the seven sections, 76 literal raw accesses in 10 modules plus the `Kind.section`/`Kind.requests` accesses, 44 call sites of `pipeline.entry`, `candidates.entry` and `write_release_trigger`, the name `version` taken by the release version, and no record version;
    - that no saving is claimed;
    - the candidate `beads-orch-yb73`, REQ-625 to REQ-631 and the capability `unit-records`.
  - It implements ADR-0119 Decision 5 for the PipelineRun, ReleaseRun, Ranking and Proposal units and builds on ADR-0124 and ADR-0131. Add a note under ADR-0119 Decision 5 in `docs/adr/0119-target-architecture.md` that links ADR-0135.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0135` and the areas `architecture`, `state` and `pipeline`.
  - `docs/security/security-requirements.md`: index lines for REQ-625 to REQ-631, as `unit-records: <requirement name>`. No risk is added: the records hold only data orch already stores, the placeholder checks of `pipeline.render` stay, and the `release` step keeps its moves (design "Invariants").
  - Files: `docs/adr/0135-unit-records-runs.md`, `docs/adr/0119-target-architecture.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Records and the repositories

- [ ] 2.1 The record and value types and their states (REQ-625, REQ-626, design Decisions 1 and 2).
  - `core/units.py`:
    - the records `PipelineRunRecord` and `ReleaseRunRecord` over a frozen base, the sub-record `ProposalRecord` and the record `RankingRecord`;
    - the values `RunHold`, `CloseCheck`, `SlotWait`, `InFlightChange`, `ParkedProposal`, `RunRequest` and `ReleaseTrigger`;
    - the enums `RunState`, `ProposalState` and `RankingState`;
    - `ref` (`None` before the first run or ranking), `evolve`, `to_unit`, `proposals()` and the transition methods of Decision 2.

    A transition never refuses. An unknown field name passed to `evolve` raises `TypeError`.
  - Files: `src/beads_orch/core/units.py`, `tests/unit/test_core_vocabulary.py`.
  - Verify (unit):
    - "Proposal states" and "Ranking states" as `test_req626_…` at type level;
    - every transition sets the fields Decision 2 names, compared with today's `_begin`, `_note_proposed`, `_park_for_expedited`, `_resume_parked` and `candidates.store` on the same input;
    - the records are frozen, `ref` is the run reference of today's run events, and `to_unit` gives kind, ref, version and state;
    - the existing tests of `test_core_vocabulary.py`, `test_import_boundaries.py` and `test_architecture_parity.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_core_vocabulary.py tests/unit/test_import_boundaries.py tests/unit/test_architecture_parity.py`

- [ ] 2.2 The repositories, their Protocols and the merge rule (REQ-625, REQ-627, REQ-628, REQ-629, design Decisions 3, 4 and 5).
  - `ports/units.py`: the Protocols `RunRepository` and `RankingRepository`.
  - `store/runs.py` (new): `StateRuns(s)` and `runs(s)`:
    - `run`, `put`, `requests`, `add_request`, `drop_request`, `triggers`, `add_trigger` and `drop_trigger` as in Decision 3;
    - the reading rules of today's `pipeline._entry`, `slots.in_flight_of` and `slots.slot_wait_of`, with the malformed log of Decision 5;
    - `record_version` written, `v` kept, the release version stored as `version`, `extra` written back;
    - `migrate_unreleased(doc)`, moved from `pipeline.follow_ups` with its log lines.
  - `store/ranking.py` (new): `StateRanking(s)` and `ranking(s)` with the reading rules of today's `candidates.entry` and a `put` that writes only changed keys.
  - Module-level imports of both: only `core`, `ports`, `config` and `util`; the id and name checks are imported inside the reading functions (design "Risks").
  - `state.py`: `save_state` stores `record_version` by advances when a saver's whole `pipeline` or `release_pipeline` entry wins over a changed disk entry, and merges the `candidates` key `record_version` by advances (Decision 4). Every other merge and log line stays.
  - Files: `src/beads_orch/ports/units.py`, `src/beads_orch/store/runs.py`, `src/beads_orch/store/ranking.py`, `src/beads_orch/state.py`, `tests/unit/test_run_store.py` (new), `tests/unit/test_ranking_store.py` (new), `tests/unit/test_state.py`.
  - Verify (unit, in-memory state dict and a temporary `C.state_file`):
    - "Kinds from sections", "Unknown field kept", "Malformed field" and "Entry of another schema ignored" as `test_req625_…`;
    - "Malformed steps hold the run" as `test_req626_…`;
    - "Write advances the version", "Stale write refused" and "Trigger at most once" as `test_req627_…`;
    - "Ranking stored" and "Pins merged" as `test_req628_…`, the second with two loaded copies and `save_state`;
    - "State of an older orch", "Release version kept" and "Whole-entry merge counts both writes" as `test_req629_…`, with a `state.json` fixture in today's layout;
    - for each stored layout in the existing fixtures of `test_pipeline_state.py`, `test_release_pipeline_state.py` and `test_candidates_state.py`, the record holds the same values as today's `pipeline.entry` and `candidates.entry` (parametrized);
    - the existing tests of `test_state.py`, `test_change_store.py` and `test_ticket_store.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_run_store.py tests/unit/test_ranking_store.py tests/unit/test_state.py tests/unit/test_change_store.py tests/unit/test_ticket_store.py tests/unit/test_pipeline_state.py tests/unit/test_release_pipeline_state.py tests/unit/test_candidates_state.py tests/unit/test_import_boundaries.py`

## 3. Move the callers

- [ ] 3.1 Move the run core of `pipeline.py` and the callers of `pipeline.entry` (REQ-626, REQ-627, REQ-630, design Decisions 3 and 6).
  - `pipeline.py`:
    - `entry`, `_entry`, `_put`, `_defaults` and `Kind.section`/`Kind.requests` are replaced by `runs(s).run(kind, db)` and `put`;
    - `tick_repo`, `_begin`, the holds, `_apply_requests`, `_collect_triggers`, `_drop_triggers`, `drop_orphans`, `_start_condition`, `_prune_in_flight`, `_early_start`, `note_tick`, `note_start`, `restart_cancelled`, `restart_failed`, `_run_event` and `_run_closed` take and return records;
    - `next_batch`, `next_choice` and `expedited_batch` take the run record, and `_view` and the `fresh` copies are removed;
    - the step runner builds `StepContext` with `entry` (a dict of the stored form), `data` and the new `record`, and stores `data` through `put`. Until 3.2, a built-in step's changed `entry` is converted back into a record (the bridge of Decision 6);
    - `follow_ups` calls `store.runs.migrate_unreleased`.
  - Callers that move with this task:
    - `cli.py`: `orch pipeline`, `orch release` and their requests (`add_request`), and `orch status`;
    - `loop.py`, `kinds.py` and `app/reactions.py`: their run reads and the release trigger (`add_trigger(..., once=True)`; `state.write_release_trigger` is removed);
    - `slots.py` (`units`, `count`, `_entry_of`, `plan_name`), `gitops.py` (its two run reads), `flow.py` and `graph.py`: read the run record.
  - Output and log lines stay byte for byte the same.
  - Files:
    - source: `src/beads_orch/pipeline.py`, `src/beads_orch/cli.py`, `src/beads_orch/loop.py`, `src/beads_orch/kinds.py`, `src/beads_orch/app/reactions.py`, `src/beads_orch/slots.py`, `src/beads_orch/gitops.py`, `src/beads_orch/flow.py`, `src/beads_orch/graph.py`, `src/beads_orch/state.py`;
    - tests: `tests/unit/test_pipeline.py`, `tests/unit/test_pipeline_state.py`, `tests/unit/test_release_pipeline_state.py`, `tests/unit/test_pipeline_hold.py`, `tests/unit/test_pipeline_restart.py`, `tests/unit/test_pipeline_version.py`, `tests/unit/test_pipeline_values.py`, `tests/unit/test_pipeline_follow_up.py`, `tests/unit/test_cli_release.py`, `tests/unit/test_slots.py`, `tests/unit/test_flow.py`, `tests/unit/test_graph.py`, `tests/unit/test_event_reactions.py`, `tests/integration/test_pipeline_cli.py`, `tests/integration/test_release_cli.py`, `tests/integration/test_release_flag.py`, `tests/integration/test_release_pipeline.py`, `tests/integration/test_pipeline_release.py`, `tests/integration/test_pipeline_follow_up.py`, `tests/integration/test_status_pipeline.py`, `tests/integration/test_snapshot_slots.py`, `tests/integration/test_req_graph.py`.
  - Verify:
    - unit: "Request consumed" as `test_req627_…`, extending `test_pipeline.py`; "Plugin data kept" and "Plugin reads the entry" as `test_req630_…`, extending `test_pipeline.py`;
    - integration: the existing tests of the listed files pass, with every assertion kept;
    - e2e: `tests/e2e/test_pipeline_flow.py`, `tests/e2e/test_release_pipeline_flow.py` and `tests/e2e/test_pipeline_restart.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_pipeline.py tests/unit/test_pipeline_state.py tests/unit/test_release_pipeline_state.py tests/unit/test_pipeline_hold.py tests/unit/test_pipeline_restart.py tests/unit/test_pipeline_version.py tests/unit/test_pipeline_values.py tests/unit/test_pipeline_follow_up.py tests/unit/test_cli_release.py tests/unit/test_slots.py tests/unit/test_flow.py tests/unit/test_graph.py tests/unit/test_event_reactions.py tests/integration/test_pipeline_cli.py tests/integration/test_release_cli.py tests/integration/test_release_flag.py tests/integration/test_release_pipeline.py tests/integration/test_pipeline_release.py tests/integration/test_pipeline_follow_up.py tests/integration/test_status_pipeline.py tests/integration/test_snapshot_slots.py tests/integration/test_req_graph.py tests/e2e/test_pipeline_flow.py tests/e2e/test_release_pipeline_flow.py tests/e2e/test_pipeline_restart.py`

- [ ] 3.2 Move the built-in step kinds and the proposals (REQ-626, REQ-630, design Decisions 2 and 6).
  - `pipeline.py`: `close-candidates`, `command:`, `human:`, `release`, `follow-up`, `restart-self`, `trigger-release` (`add_trigger(..., once=False)`), `propose`, `approve-proposal` and `plan`, with `_chosen_batch`, `_note_proposed`, `_drop_dead_parked`, `_resume_parked`, `_park_for_expedited`, `_record_in_flight` and the slot wait, read `ctx.record` and write the next record through the transitions of Decision 2. No built-in step changes `ctx.entry`.
  - The bridge of task 3.1 is removed: the runner stores only `data` from a step's context.
  - The `release` step reads `release_version` and `tag` from the record; its moves through `merge_into` and its tag are unchanged.
  - Files: `src/beads_orch/pipeline.py`, `tests/unit/test_pipeline_proposal.py`, `tests/unit/test_pipeline_batch.py`, `tests/unit/test_pipeline_candidates.py`, `tests/unit/test_pipeline_parallel.py`, `tests/unit/test_pipeline_agent_hold.py`, `tests/unit/test_pipeline_ast.py`, `tests/integration/test_pipeline_command.py`, `tests/integration/test_gitops_release.py`.
  - Verify:
    - unit: "Proposal states" as `test_req626_…` on a run that proposes, parks and resumes, extending `test_pipeline_proposal.py`;
    - unit and integration: the existing tests of the listed files pass;
    - e2e: `tests/e2e/test_pipeline_propose.py`, `tests/e2e/test_pipeline_parallel.py`, `tests/e2e/test_pipeline_check_steps.py` and `tests/e2e/test_release_pipeline_flow.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_pipeline_proposal.py tests/unit/test_pipeline_batch.py tests/unit/test_pipeline_candidates.py tests/unit/test_pipeline_parallel.py tests/unit/test_pipeline_agent_hold.py tests/unit/test_pipeline_ast.py tests/unit/test_pipeline.py tests/integration/test_pipeline_command.py tests/integration/test_gitops_release.py tests/e2e/test_pipeline_propose.py tests/e2e/test_pipeline_parallel.py tests/e2e/test_pipeline_check_steps.py tests/e2e/test_release_pipeline_flow.py`

- [ ] 3.3 Move the ranking (REQ-626, REQ-628, design Decision 3).
  - `candidates.py`: `entry` is replaced by `ranking(s).ranking()`. `store`, `drop_pins`, `apply`, `stored_bug_step`, `keep_bug_step`, the shown order and the readers of `where`, `pins` and `applied` take and return `RankingRecord` and write through `put`.
  - `kinds.py` (the open rank ticket), `loop.py` (`asked`, `done_seen`), `cli.py` (`orch candidates` and its `pin`, `accept` and `rank` commands) and `pipeline.py` (`_mark_rank`, `_batch_skip`, the pin drops of `_note_proposed`) read and write the ranking record.
  - Output and log lines stay byte for byte the same.
  - Files: `src/beads_orch/candidates.py`, `src/beads_orch/kinds.py`, `src/beads_orch/loop.py`, `src/beads_orch/cli.py`, `src/beads_orch/pipeline.py`, `tests/unit/test_candidates_state.py`, `tests/unit/test_candidate_ranking.py`, `tests/unit/test_candidates_request.py`, `tests/unit/test_candidates_due.py`, `tests/unit/test_candidates_guard.py`, `tests/unit/test_candidates_triggers.py`, `tests/unit/test_candidates_rank_kind.py`, `tests/unit/test_rank_steps_run.py`, `tests/unit/test_rank_steps_bugs.py`, `tests/integration/test_candidates_apply.py`, `tests/integration/test_candidates_cli.py`.
  - Verify:
    - unit: "Ranking states" as `test_req626_…` through `kinds` opening and closing a rank ticket, extending `test_candidates_rank_kind.py`;
    - unit and integration: the existing tests of the listed files pass;
    - e2e: `tests/e2e/test_candidate_ranking.py` passes unchanged.
  - Gate: `python -m pytest -q tests/unit/test_candidates_state.py tests/unit/test_candidate_ranking.py tests/unit/test_candidates_request.py tests/unit/test_candidates_due.py tests/unit/test_candidates_guard.py tests/unit/test_candidates_triggers.py tests/unit/test_candidates_rank_kind.py tests/unit/test_rank_steps_run.py tests/unit/test_rank_steps_bugs.py tests/integration/test_candidates_apply.py tests/integration/test_candidates_cli.py tests/e2e/test_candidate_ranking.py`

## 4. Remove the old path

- [ ] 4.1 Extend the boundary test (REQ-631, design Decision 7).
  - `tests/unit/test_ticket_store_boundary.py`: a third group `RUNS_GROUP` with the seven sections, exempting `state.py`, `store/runs.py` and `store/ranking.py`, plus a check that `pipeline.entry`, `candidates.entry`, `write_release_trigger`, `Kind.section` and `Kind.requests` are neither defined nor used outside the stores. The C1 and C2 groups keep their exemptions and every check.
  - Remove any access the check still finds in `src/beads_orch`.
  - Files: `tests/unit/test_ticket_store_boundary.py`, any module of `src/beads_orch` the check names.
  - Verify (unit):
    - every scenario of REQ-631 as `test_req631_…`: the check on the tree, plus snippets for "Raw access found", "Other uses of the names allowed" and "Old readers removed";
    - the REQ-592 and REQ-613 tests pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_ticket_store_boundary.py tests/unit/test_run_store.py tests/unit/test_ranking_store.py tests/unit/test_import_boundaries.py`

## 5. Docs and changelog

- [ ] 5.1 Update the docs and the changelog.
  - `docs/architecture.md`:
    - the module map lists `store/runs.py` and `store/ranking.py`, and `core/units.py` with its new types;
    - the rows of `pipeline.py` and `candidates.py` drop `entry`, the `Kind` sections and `write_release_trigger`, and say that their state is read and written through the repositories;
    - the state table names `record_version` for `pipeline`, `release_pipeline` and `candidates` and says that `v` stays the schema.
  - `docs/architecture-target.md`: step C3 is done; link ADR-0135.
  - `docs/extending.md`: `StepContext` lists `record` (read-only); `entry` is a copy and a write to it is not stored.
  - No guide page or feature registration changes: no key, command, prompt or user-visible mechanism is added (proposer rule 7).
  - Fragment: `changelog.d/+beads-orch-yb73.changed.md`. It says that pipeline, release, request, trigger and ranking state in `state.json` is read and written through typed records with explicit states, that entries gain `record_version`, that unknown fields are now kept, that a plugin's write to `ctx.entry` is no longer stored, and that `StepContext.record` is new.
  - Files: `docs/architecture.md`, `docs/architecture-target.md`, `docs/extending.md`, `changelog.d/+beads-orch-yb73.changed.md`.
  - Verify (unit): the docs-site and mechanism-guide tests pass, and `towncrier build --draft --version 0.0.0` lists the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_mechanism_guide.py && towncrier build --draft --version 0.0.0`

## 6. Integration

- [ ] 6.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate unit-records-runs --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate unit-records-runs --strict`

## Workflow follow-up

- After the release, compare the size in bytes of beads-orch's `state.json` and of its `pipeline`, `release_pipeline` and `candidates` sections with the last size before the release, on three days. Report the numbers and whether each entry carries `record_version`.
- Over the first two weeks, count the log lines `state: <key> <field> malformed` for `pipeline:`, `release_pipeline:` and `candidates` keys and report them. File a bug for each one that no hand edit of `state.json` explains.
- Check that no `StaleRecord` appeared in the dispatcher log or in a failed attempt. File a bug for each one.
- Compare the output of `orch pipeline`, `orch release` and `orch candidates` of one day before and one day after the release for the same runs and ranking. File a bug for any difference.
- Check that the first change run and the first release run after the release reach `done` and that their run events and journal lines match those of the last runs before it.
