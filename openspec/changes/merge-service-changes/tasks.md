# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-639 to REQ-641; MODIFIED REQ-621, REQ-622 and REQ-624 keep their ids;
- ADR number ADR-0137.

Where the tests go:
- **Unit:** the spec types, the service with in-memory ports (no process), the spec builders with stubbed lookups, the parity rows and the AST guard.
- **Integration:** `Vcs.detached` against git (contract test), the switched `do_merge` for a change epic, a bug batch and a mini change, the start and the retried epilogue, all with the fake `bd` and temporary git repos.
- **e2e:** no new test. `tests/e2e/test_flow.py`, `tests/e2e/test_req_change_merge.py`, `tests/e2e/test_replan_mini_change.py` and `tests/e2e/test_release_pipeline_flow.py` pass unchanged in what they check.

No test may call a real model or a real `bd`. No existing test is weakened or removed. A test that calls `_merge_change` or `specs._change_merge`, or patches `_finish_replan`, moves to `do_merge`, `app.merge.change_ready` or the mini-change effect and keeps its assertions. Requirement tests are named `test_req<n>_…`.

Task 3.1 depends on 2.1. Task 4.1 depends on 2.1 and 3.1. Task 4.2 depends on 4.1. Tasks 5.1 and 6.1 depend on 4.2. Task 7.1 depends on 4.2. Task 8.1 depends on every other task.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0137-merge-service-changes.md` and the security index.
  - The ADR records design Decisions 1–7 with their rejected alternatives, the invariants, the risks, the one visible difference (the retried change epilogue publishes its events and deletes the branch) and the migration.
  - It states the facts of the proposal's Why: the line ranges of `_merge_change`, `_finish_change_merge`, `specs._change_merge` and `_finish_replan` on develop `b328097a`, and the test files that name them.
  - It says that no saving is claimed, names the candidate `beads-orch-ox4y` (full), REQ-639 to REQ-641, the modified REQ-621, REQ-622 and REQ-624, and the capability `merge-service`.
  - It implements ADR-0119 Decision 3 for the change-level merges (step B2). It amends:
    - ADR-0133 "Non-goals": the bug batch's merge into the base moves in B2; its pipeline steps stay in B3;
    - ADR-0105 Decision 3: the mini change is finished by the `mini-change` after-effect of the merge service, no longer after `_after_merge`.

    Add an amendment note linking ADR-0137 below each amended part.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0137` and the areas `architecture`, `merge` and `changes`.
  - `docs/security/security-requirements.md`: index lines for REQ-639 to REQ-641 as `merge-service: <requirement name>` (the modified REQ-621, REQ-622 and REQ-624 keep their index lines), and a mapping paragraph like the one of ADR-0133. Explain why no risk is added: branches still move only by `GitVcs.merge_into`; the detached checkout lies below the worktree root and moves no branch; the integration branch is deleted only after its merge; no new push, tag, input or subprocess kind; the gate command still comes from `gitops.test_cmd`.
  - Files: `docs/adr/0137-merge-service-changes.md`, `docs/adr/0133-merge-service.md`, `docs/adr/0105-replanned-mini-change.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Types and ports

- [ ] 2.1 Add the sync rule, the detached checkout and the sync effect (REQ-639, REQ-640; design Decisions 2 and 3).
  - `core/merge.py`: `SYNC_RULES` gains `integration`; `MergeSpec` gains `detached: bool = False`; `AfterEffects.finish_replan` is removed.
  - `ports/merge.py`: `MergeEffects.sync(spec) -> SyncOutcome`.
  - `ports/vcs.py`: `Vcs.detached(branch) -> AbstractContextManager[Path]`. `adapters/git.py`: `GitVcs.detached` over `gitops._change_worktree` through the module attribute: remove a stale checkout, `git worktree add --detach`, and on exit `git worktree remove --force` with the log line `<db>: temporary worktree <p> not removed: <e>` on failure. The fake Vcs in `tests/fakes` or the unit tests yields a temporary directory.
  - Files: `src/beads_orch/core/merge.py`, `src/beads_orch/ports/merge.py`, `src/beads_orch/ports/vcs.py`, `src/beads_orch/adapters/git.py`, `src/beads_orch/app/merge.py` (drop the `finish_replan` uses only), `tests/unit/test_merge_spec.py`, `tests/unit/test_app_merge_specs.py`, `tests/integration/test_contract_vcs.py`.
  - Verify:
    - unit: a spec with sync `integration` and `detached` is valid, and an unknown sync rule still raises `ValueError`;
    - integration (temporary git repos): inside `detached` the checkout exists at the branch tip with a detached HEAD; after the block, and after an exception inside it, the checkout is gone and the branch did not move, for `GitVcs` and the fake;
    - the import-boundary and port-boundary tests pass.
  - Gate: `python -m pytest -q tests/unit/test_merge_spec.py tests/unit/test_app_merge_specs.py tests/unit/test_import_boundaries.py tests/unit/test_port_boundaries.py tests/integration/test_contract_vcs.py`

## 3. The service

- [ ] 3.1 Run the integration sync and the detached checkout in `MergeService` (REQ-639, REQ-641; design Decisions 2, 3 and 6).
  - `services/merge.py`:
    - sync `integration` calls `effects.sync` before each attempt; `conflict` → kind `change`, `retry` → kind `moved`, text `Merging <target> into <source> did not finish (<state>).`; `merged` enables the base-merge-on-accepted check;
    - `detached` opens `vcs.detached(spec.source)` per attempt; pin, approval check, gate, unchanged-head check and `merge_into` run inside; the epilogue runs after the block;
    - `finish` skips the close, the transition and the events when the tracker row is `closed`, and still runs `before_close` and `after_close`.
  - Files: `src/beads_orch/services/merge.py`, `tests/unit/test_merge_service.py`.
  - Verify (unit, in-memory ports):
    - "Base sync conflicts", "Base moved during the change gate" and "Failing change gate" as `test_req639_…`, with the fake checkout counted open and closed;
    - "Epic closed by hand after the merge" as `test_req641_…` at the service level (no close, no publish, both effects run);
    - the order of the port calls for a passing detached merge;
    - the existing `tests/unit/test_merge_service.py` cases pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_merge_service.py tests/unit/test_import_boundaries.py`

## 4. Switch the callers and remove the old paths

- [ ] 4.1 Build the change-level specs and effects in `app/merge.py` (REQ-621, REQ-640; design Decisions 1, 4 and 5).
  - `app/merge.py`:
    - `change_spec(db, tid, s, rec, *, decided, approved, what="")` in full (kind `bug-batch` for a `BugBatchRecord`);
    - `ticket_spec` and `finish_ticket` give kind `mini-change` when the target is the base and `gitops.replan_record_of(db, tid, s, held=True)` finds a record;
    - `GitMergeEffects`: `check` for the change kinds (resolution wait, children, decision record with scope `base`); `sync` over `gitops.sync_integration`; `before_close` and `after_close` for the change kinds and the mini change as in design Decision 4;
    - `merge_change(db, tid, s, rec, *, decided, approved)` and `change_ready(s, db, k)`. Nothing calls them yet.
  - Files: `src/beads_orch/app/merge.py`, `tests/unit/test_app_merge_specs.py`.
  - Verify (unit, stubbed `gitops` lookups): "Change epic" and "Bug batch epic" as `test_req640_…`; "Replanned ticket of a mini change" (spec part) and "Ticket without a mini change" as `test_req621_…`; the change checks return `change`, `children` and `env` in today's order.
  - Gate: `python -m pytest -q tests/unit/test_app_merge_specs.py tests/unit/test_import_boundaries.py`

- [ ] 4.2 Move the change merge, the start and the mini change onto the service, and remove the old paths (REQ-622, REQ-639, REQ-640, REQ-641; design Decisions 1, 4 and 6).
  - `gitops.do_merge`: for a change epic, the `ValueError` for a base that may not move, then `app.merge.merge_change`. `gitops.finish_merged`: a change epic calls `app.merge.finish_change` with `what="recovered: "`. Remove `_merge_change`, `_finish_change_merge` and `_finish_replan`.
  - `specs.sync_specs`: `_finish` without an integration branch, otherwise `app.merge.change_ready`. Remove `specs._change_merge` and the `change_merge` check in `_finish`.
  - Update the docstrings and comments that name the removed functions (`gitops.finish_closed_replans`, `app/merge.py`).
  - Tests: move `tests/unit/test_gitops.py` (the `_merge_change` cases), `tests/integration/test_review_record.py`, `tests/integration/test_test_budget.py` and `tests/integration/test_req_replan_mini_change_edges.py` to the new entry points; keep their assertions.
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/specs.py`, `src/beads_orch/app/merge.py`, `tests/unit/test_gitops.py`, `tests/unit/test_specs.py`, `tests/integration/test_review_record.py`, `tests/integration/test_test_budget.py`, `tests/integration/test_req_replan_mini_change_edges.py`, `tests/integration/test_merge_service.py`.
  - Verify (integration, fake `bd`, temporary git repos):
    - "Change merged", "Change merge starts", "Failed close retried" (no second test-debt candidate, no second decision registration) and "Repo without integration branches" as `test_req639_…`/`test_req641_…` in `tests/integration/test_merge_service.py`;
    - "Replanned ticket of a mini change" end to end in the merge as `test_req621_…`;
    - every test file that names `do_merge`, `_merge_change`, `_change_merge`, `_finish` or `_finish_replan` passes;
    - the e2e tests named above pass unchanged.
  - Gate: `python -m pytest -q tests/integration/test_merge_service.py tests/unit/test_gitops.py tests/unit/test_specs.py tests/unit/test_pipeline_parallel.py tests/integration/test_review_record.py tests/integration/test_test_budget.py tests/integration/test_req_replan_mini_change_edges.py tests/integration/test_change_merge.py tests/integration/test_events_outbox.py tests/integration/test_release_flag.py tests/integration/test_gate_scope.py tests/integration/test_pipeline_follow_up.py tests/integration/test_req_change_integration_sync.py tests/integration/test_req_change_integration_names.py tests/integration/test_req_integration_conflicts.py tests/integration/test_decisions_merge.py tests/integration/test_notify_events.py tests/integration/test_approval_merge.py tests/integration/test_req_approval_head.py tests/e2e/test_flow.py tests/e2e/test_req_change_merge.py tests/e2e/test_replan_mini_change.py tests/e2e/test_release_pipeline_flow.py`

## 5. Parity rows

- [ ] 5.1 Turn the three change-level rows of the parity matrix into checks (REQ-624; design Decision 7).
  - `tests/unit/test_architecture_parity.py`: `SERVICE_KINDS` adds `change-merge`, `mini-change` and `bug-batch`; `merge_events` builds their specs with in-memory ports. The rows `resolution`, `release-into-release-branch` and `release-merge-back` stay strict xfails.
  - Files: `tests/unit/test_architecture_parity.py`, `tests/unit/test_merge_service.py` (shared spec helper only, if needed).
  - Verify (unit): "Ticket kinds checked" as `test_req624_…`: five rows pass, three are reported as xfailed.
  - Gate: `python -m pytest -q tests/unit/test_architecture_parity.py`

## 6. Boundary check

- [ ] 6.1 Extend the AST guard to the change merge (REQ-622; design Decision 7).
  - `tests/unit/test_merge_service_boundary.py`: `ALLOWED_MERGE_INTO` loses `gitops.py`; a definition of `_merge_change`, `_finish_change_merge`, `_finish_replan` or `_change_merge` is a finding; a close with a reason starting `Change merged into` outside `services/merge.py` is a finding.
  - Files: `tests/unit/test_merge_service_boundary.py`.
  - Verify (unit): "Second path found" and "Second change close found" on snippets, and a clean tree, as `test_req622_…`.
  - Gate: `python -m pytest -q tests/unit/test_merge_service_boundary.py tests/unit/test_import_boundaries.py`

## 7. Docs

- [ ] 7.1 Update the architecture pages and the guide, and add the fragment.
  - `docs/architecture.md`: the change merge, the bug batch merge and the mini change run through the merge service; remove the removed functions from the module map; `specs._finish` serves repos without integration branches.
  - `docs/architecture-target.md`: B2 is done with a link to ADR-0137.
  - `docs/guide/how/integration-branches.md`: one sentence: when the epic's close fails after a change merge, the next pass closes it, publishes the merge events once and deletes the integration branch.
  - `changelog.d/+beads-orch-ox4y.changed.md`: change merges, bug batch merges and mini changes run through the one merge service; a change whose close failed after its merge now gets its merge events and loses its integration branch at the next pass.
  - Files: `docs/architecture.md`, `docs/architecture-target.md`, `docs/guide/how/integration-branches.md`, `changelog.d/+beads-orch-ox4y.changed.md`.
  - Verify (unit): the docs-site and mechanism-guide tests pass, and `towncrier build --draft --version 0.0.0` shows the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_mechanism_guide.py && towncrier build --draft --version 0.0.0`

## 8. Integration

- [ ] 8.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate merge-service-changes --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate merge-service-changes --strict`

## Workflow follow-up

- After the first change merge after the release, check that the log has no `temporary worktree … not removed` line, that the integration branch is gone, and that the change's `UnitMerged` is in the outbox once.
- After the first mini change after the release, check that the record `<db>:replan/<ticket>` is done and its integration branch is gone.
- Over the first two weeks after the release, check the dispatcher log for `could not close the ticket after the merge` on a change epic, and report for each case whether the next pass closed the epic, published its `UnitMerged` once and deleted the integration branch.
