# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-653 to REQ-656; MODIFIED REQ-622, REQ-624 and REQ-584 keep their ids;
- ADR number ADR-0140.

Where the tests go:
- **Unit:** the spec and step types, the service with in-memory ports (no process), the spec builders with stubbed lookups, the hook filter, the parity rows and the AST guard.
- **Integration:** `Vcs.merge_commit_of` and `Vcs.auto_merge` against git (contract test), the `merges` store, the release merges, the resolution merge, the resume and the migration, all with the fake `bd` and temporary git repos.
- **e2e:** no new test. `tests/e2e/test_flow.py`, `tests/e2e/test_pipeline_flow.py`, `tests/e2e/test_pipeline_restart.py` and `tests/e2e/test_release_pipeline_flow.py` pass unchanged in what they check.

No test may call a real model or a real `bd`. No existing test is weakened or removed. A test that calls or patches `finish_merged`, `_merged_into`, `loop._finish_merged`, `finish_ticket`, `finish_change`, `gitops.auto_merge`, `_release_merge` or `_release_back` moves to `app.merge.resume_all`, `GitVcs.auto_merge`, `app.merge.resolution_preview` or `app.merge.merge_release` and keeps its assertions. Requirement tests are named `test_req<n>_…`.

Task 3.1 depends on 2.1. Tasks 4.1 and 4.2 depend on 3.1. Task 4.3 depends on 4.2. Task 5.1 depends on 4.1 and 4.3. Task 5.2 depends on 5.1. Tasks 6.1 and 7.1 depend on 5.2. Task 8.1 depends on 5.2. Task 9.1 depends on every other task.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0140-merge-service-rest.md` and the security index.
  - The ADR records design Decisions 1–7 with their rejected alternatives, the invariants, the risks, the visible differences and the migration:
    - a failed close is finished at the next pass;
    - a stopped release goes on from its merge commit.
  - It states the facts of the proposal's Why: the line ranges on develop `67bf3b8a` and the 12 test files that name the removed functions.
  - It says that no saving is claimed and names the extra save per merge. It names the candidate `beads-orch-un4i` (full), REQ-653 to REQ-656, the modified REQ-622, REQ-624 and REQ-584, and the capabilities `merge-service` and `domain-events`.
  - It implements ADR-0119 Decision 3 for the last three merge kinds (step B3), so every merge kind runs through the service. It amends:
    - ADR-0133 Decision 4 and ADR-0137 Decision 6: the recovery and the retried change epilogue are the resume of a saved merge step;
    - ADR-0038: the automatic merge of a resolution is `Vcs.auto_merge`, run by `MergeService.preview`;
    - ADR-0103: the release merges run through the merge service and the run records `merged_back`.

    Add an amendment note linking ADR-0140 below each amended part.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0140` and the areas `architecture`, `merge` and `release`.
  - `docs/security/security-requirements.md`:
    - index lines for REQ-653 to REQ-656 as `merge-service: <requirement name>` (the modified requirements keep their lines);
    - a mapping paragraph like the one of ADR-0137. It explains why no risk is added: branches still move only by `GitVcs.merge_into` (the release branch by `move_branch` as before); the release creates only `v<version>` and never pushes; `auto_merge` stays confined to the worktree root and moves no ref; stored steps hold only orch-written refs and are validated before a resume.
  - Files: `docs/adr/0140-merge-service-rest.md`, `docs/adr/0133-merge-service.md`, `docs/adr/0137-merge-service-changes.md`, `docs/adr/0038-integration-conflicts.md`, `docs/adr/0103-release-pipeline.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Types, ports, adapter and store

- [ ] 2.1 Add the step type, the new rules, the ports and their adapter and store (REQ-654, REQ-655, REQ-656; design Decisions 1–5).
  - `core/merge.py`: `GATE_SCOPES` gains `none`; `SYNC_RULES` gains `release`; frozen `MergeStep(unit, kind, source, target, pinned, at)`.
  - `ports/merge.py`: `MergeSteps` with `get`, `put`, `drop` and `all`. `ports/vcs.py`: `AutoMerge(tree, paths)`, `Vcs.merge_commit_of(tip, target) -> str | None` and `Vcs.auto_merge(ours, theirs) -> AutoMerge | None`.
  - `adapters/git.py`:
    - `GitVcs.merge_commit_of`: the check of `gitops._merged_into`, returning the merge commit;
    - `GitVcs.auto_merge`: the body of `gitops.auto_merge` and `_automerge_worktree`, confined to the worktree root, no ref moved, worktree removed in `finally`.

    `gitops` keeps its functions until tasks 4.1 and 5.2 switch the callers.
  - `tests/fakes/vcs.py`: both methods, with a configurable merge commit and tree.
  - `store/merges.py`: the `merges` section, keyed by `str(unit)`, `schema: 1`; `state._DICT_SECTIONS` gains `merges`.
  - Files: `src/beads_orch/core/merge.py`, `src/beads_orch/ports/merge.py`, `src/beads_orch/ports/vcs.py`, `src/beads_orch/adapters/git.py`, `src/beads_orch/store/merges.py`, `src/beads_orch/state.py`, `tests/fakes/vcs.py`, `tests/unit/test_merge_spec.py`, `tests/unit/test_merge_store.py` (new), `tests/unit/test_state.py`, `tests/integration/test_contract_vcs.py`.
  - Verify:
    - unit: specs with gate scope `none` and sync `release` are valid, and unknown values still raise `ValueError`;
    - unit: a step round-trips through the store; two copies of the state that each add a step keep both after `save_state`;
    - integration (temporary git repos), for `GitVcs` and the fake:
      - `merge_commit_of` finds the merge commit of a merged tip and returns None for an unmerged one;
      - `auto_merge` returns the tree and the conflicted paths of a conflicting merge, moves no ref and leaves no worktree, also when git fails;
    - the import-boundary and port-boundary tests pass.
  - Gate: `python -m pytest -q tests/unit/test_merge_spec.py tests/unit/test_merge_store.py tests/unit/test_state.py tests/unit/test_import_boundaries.py tests/unit/test_port_boundaries.py tests/integration/test_contract_vcs.py`

## 3. The service

- [ ] 3.1 Save and drop steps, and add gate scope `none`, sync `release`, the no-close epilogue, `resume` and `preview` to `MergeService` (REQ-653, REQ-654, REQ-655, REQ-656; design Decisions 1–5).
  - `services/merge.py`:
    - the constructor takes `steps: MergeSteps`;
    - `steps.put` right before `merge_into`, and `steps.drop` when it does not succeed;
    - gate scope `none` skips `gate.run`;
    - sync `release` calls `effects.sync` and returns kind `sync` on `conflict` or `retry`;
    - `finish` with an empty close reason reads no row, closes nothing, writes no ticket record and publishes only `UnitMerged`; `finish` drops the step after `after_close`, and a failed close keeps it;
    - `resume(step, spec)` and `preview(spec, theirs)` as in design Decisions 3 and 5.
  - `app/merge.py`: pass an in-memory `MergeSteps` that keeps nothing (a no-op), so the callers stay unchanged until task 5.1.
  - Files: `src/beads_orch/services/merge.py`, `src/beads_orch/app/merge.py`, `tests/unit/test_merge_service.py`.
  - Verify (unit, in-memory ports):
    - "Step saved before the target moves", "Step dropped after the merge", "Failed merge_into" and "Failed close keeps the step" as `test_req655_…`;
    - "Crash after the merge" and "Crash before the merge" at the service level as `test_req656_…`;
    - "No gate in a release merge" and the no-close epilogue as `test_req653_…`;
    - `preview` returns the fake's tree for a `resolution` spec and None for any other kind;
    - the existing cases of `tests/unit/test_merge_service.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_merge_service.py tests/unit/test_import_boundaries.py`

## 4. Move the remaining merge kinds

- [ ] 4.1 Give the resolution merge its own kind and build the automatic merge through the service (REQ-654; design Decision 3).
  - `app/merge.py`:
    - `ticket_spec` gives kind `resolution` with sync `none` when `gitops.resolution_of` finds a record;
    - `GitMergeEffects.preflight` holds a `resolution` spec only while the change is blocked; the `resolving` flag goes;
    - add `resolution_preview(db, tid, s, theirs)`.
  - `kinds.merge_resolution_section` calls `app.merge.resolution_preview` and keeps its texts. Remove `gitops.auto_merge` and `gitops._automerge_worktree`.
  - Files: `src/beads_orch/app/merge.py`, `src/beads_orch/kinds.py`, `src/beads_orch/gitops.py`, `tests/unit/test_app_merge_specs.py`, `tests/integration/test_req_integration_conflicts.py`, `tests/integration/test_merge_service.py`.
  - Verify:
    - unit: the spec of a resolution ticket has kind `resolution`, sync `none` and gate scope `integration`;
    - integration (fake `bd`, temporary git repos): "Resolution merged", "Blocked change holds the resolution", "Automatic merge shown to the reviewer" and "Automatic merge fails" as `test_req654_…`;
    - `tests/integration/test_req_integration_conflicts.py` passes with its `auto_merge` cases moved to `GitVcs.auto_merge`/`resolution_preview`, with the same assertions.
  - Gate: `python -m pytest -q tests/unit/test_app_merge_specs.py tests/integration/test_req_integration_conflicts.py tests/integration/test_merge_service.py tests/unit/test_import_boundaries.py`

- [ ] 4.2 Call the `merged` hook only for tickets and changes (REQ-584; design Decision 6).
  - `hooks.plugin_hooks`: `UnitMerged` of a unit whose kind is not `ticket` or `change` calls no hook.
  - Files: `src/beads_orch/hooks.py`, `tests/unit/test_plugin_hooks_subscriber.py`.
  - Verify (unit):
    - "No merged hook for a release merge" as `test_req584_…`;
    - a release run's `UnitMerged` gives no release trigger and no notification;
    - the existing cases pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_plugin_hooks_subscriber.py tests/integration/test_events_outbox.py tests/integration/test_notify_events.py`

- [ ] 4.3 Move the release merge and the merge-back onto the service (REQ-653; design Decisions 1 and 2).
  - `app/merge.py`: add `release_spec`, `ReleaseMergeEffects` (`check`, `sync` over `pipeline._merge_base_into_release`, `after_close` writing `main_merge` or `merged_back` through `store/runs.py`) and `merge_release(ctx, rel, spec) -> MergeResult`. Use the unit `release-run:<db>:<run>`.
  - `pipeline._release_merge` and `_release_back` build their specs and call `merge_release`. They map the results to today's `Outcome` values and texts. `_release_back` returns `None` when `merged_back` is set. No `merge_into` call is left in `pipeline.py`.
  - `core/units.py` or the release record's stored fields: `merged_back` is read and written like `back`. `_release_state_ok` accepts it.
  - Tests: move the cases of `tests/integration/test_pipeline_release.py`, `tests/integration/test_release_flag.py`, `tests/e2e/test_pipeline_flow.py` and `tests/e2e/test_pipeline_restart.py` that patch `_release_merge` or `_release_back` to the new entry point; keep their assertions.
  - Files: `src/beads_orch/app/merge.py`, `src/beads_orch/pipeline.py`, `src/beads_orch/core/units.py`, `src/beads_orch/store/runs.py`, `tests/unit/test_app_merge_specs.py`, `tests/unit/test_release_pipeline_state.py`, `tests/integration/test_pipeline_release.py`, `tests/integration/test_release_pipeline.py`, `tests/integration/test_release_flag.py`, `tests/e2e/test_pipeline_flow.py`, `tests/e2e/test_pipeline_restart.py`.
  - Verify:
    - unit: the two release specs (kind, source, target, gate scope `none`, sync, no retry, empty close reason);
    - integration (fake `bd`, temporary git repos): "Release merged into the release target", "Release commit moved", "Merge-back after a moved base", "Merge-back conflicts" and "No gate in a release merge" as `test_req653_…`;
    - every release test named above and `tests/e2e/test_release_pipeline_flow.py` pass.
  - Gate: `python -m pytest -q tests/unit/test_app_merge_specs.py tests/unit/test_release_pipeline_state.py tests/integration/test_pipeline_release.py tests/integration/test_release_pipeline.py tests/integration/test_release_flag.py tests/e2e/test_pipeline_flow.py tests/e2e/test_pipeline_restart.py tests/e2e/test_release_pipeline_flow.py tests/unit/test_import_boundaries.py`

## 5. One recovery

- [ ] 5.1 Save the merge step of every merge (REQ-655; design Decision 4).
  - `app/merge.py`: every service gets `store.merges.steps(s)` wrapped in `_SafeSteps`, which logs a failed save as `<unit>: could not save the merge step: <e>` and goes on.
  - Files: `src/beads_orch/app/merge.py`, `tests/integration/test_merge_service.py`.
  - Verify (integration, fake `bd`, temporary git repos):
    - "Step saved before the target moves" and "Step dropped after the merge" for a ticket, a change epic and a release merge, as `test_req655_…`;
    - a failing step save is logged and the merge still succeeds.
  - Gate: `python -m pytest -q tests/integration/test_merge_service.py tests/integration/test_change_merge.py tests/integration/test_pipeline_release.py`

- [ ] 5.2 Resume from the saved step and remove the old recovery (REQ-622, REQ-656; design Decision 5).
  - `app/merge.py`:
    - `resume_all(s, *, busy)` builds the spec of each step's kind, validates the step (hex `pinned`, the branch names its builder gives) and claims the target key without waiting;
    - `migrate_steps(s, interrupted)` runs once when the state has no `merges` section;
    - remove `finish_ticket`, `finish_change` and the `merged` case of `change_ready`.
  - `loop.py`: startup calls `migrate_steps` and `resume_all(s, busy=set())` before the interrupted-run loop; that loop no longer calls `_finish_merged`. Each pass calls `resume_all` with the keys its jobs hold, before `specs.sync_specs`. Remove `_finish_merged`.
  - `gitops.py`: remove `finish_merged` and `_merged_into`; `finish_closed_replans` skips a record whose epic has a stored step.
  - When F1 (`app/flowshadow.py`) is on develop: move its observation at `finish_ticket` into the resumed ticket epilogue. Otherwise skip this step.
  - Tests: move the cases of `tests/e2e/test_flow.py`, `tests/integration/test_change_merge.py`, `tests/integration/test_merge_service.py`, `tests/integration/test_merge_service_security.py`, `tests/integration/test_req_replan_mini_change_edges.py`, `tests/integration/test_review_record.py`, `tests/integration/test_req_claims.py`, `tests/unit/test_pipeline_restart.py` and `tests/unit/test_doctor_gate_backends.py` that name the removed functions to `resume_all`; keep their assertions.
  - Files: `src/beads_orch/app/merge.py`, `src/beads_orch/loop.py`, `src/beads_orch/gitops.py`, `src/beads_orch/app/flowshadow.py` (only if present), the test files above.
  - Verify (integration, fake `bd`, temporary git repos):
    - "Crash after the merge", "Crash before the merge", "Failed close retried at the next pass", "Release merge resumed", "Target busy" and "State of an older orch" as `test_req656_…`;
    - "Recovery after a crash" (REQ-622) passes;
    - REQ-641 "Failed close retried" and "Epic closed by hand after the merge" pass unchanged;
    - a step with a malformed `pinned` is dropped and logged without a git call;
    - the e2e tests named at the top pass unchanged.
  - Gate: `python -m pytest -q tests/integration/test_merge_service.py tests/integration/test_merge_service_security.py tests/integration/test_change_merge.py tests/integration/test_req_replan_mini_change_edges.py tests/integration/test_review_record.py tests/integration/test_req_claims.py tests/unit/test_pipeline_restart.py tests/unit/test_doctor_gate_backends.py tests/e2e/test_flow.py tests/e2e/test_pipeline_restart.py tests/e2e/test_req_change_merge.py tests/e2e/test_replan_mini_change.py tests/unit/test_import_boundaries.py`

## 6. Parity rows

- [ ] 6.1 Turn the last three rows of the parity matrix into checks (REQ-624; design Decision 7).
  - `tests/unit/test_architecture_parity.py`: `SERVICE_KINDS` holds all eight kinds; `merge_events` builds the `resolution` and the two release specs with in-memory ports; no row keeps an xfail marker.
  - Files: `tests/unit/test_architecture_parity.py`, `tests/unit/test_merge_service.py` (shared spec helper only, if needed).
  - Verify (unit): "Ticket kinds checked" as `test_req624_…`: eight rows pass.
  - Gate: `python -m pytest -q tests/unit/test_architecture_parity.py`

## 7. Boundary check

- [ ] 7.1 Extend the AST guard (REQ-622, REQ-655; design Decision 7).
  - `tests/unit/test_merge_service_boundary.py`:
    - `ALLOWED_MERGE_INTO` loses `pipeline.py`;
    - `REMOVED_NAMES` adds `finish_merged`, `_merged_into`, `_finish_merged`, `finish_ticket` and `finish_change`;
    - a top-level `auto_merge` is a finding;
    - a `put` or `drop` on the merge steps, or a write of the `merges` section, outside `services/merge.py`, `store/merges.py` and `app.merge.migrate_steps` is a finding.
  - Files: `tests/unit/test_merge_service_boundary.py`.
  - Verify (unit): "Second path found" and "Second change close found" on snippets, a step writer on a snippet, and a clean tree, as `test_req622_…`/`test_req655_…`.
  - Gate: `python -m pytest -q tests/unit/test_merge_service_boundary.py tests/unit/test_import_boundaries.py`

## 8. Docs

- [ ] 8.1 Update the architecture pages, the extension guide and the merge guide, and add the fragment.
  - `docs/architecture.md`: every merge kind runs through the merge service; the `merges` section and the resume; remove the removed functions from the module map.
  - `docs/architecture-target.md`: B3 is done with a link to ADR-0140.
  - `docs/extending.md`: the `merged` hook runs for ticket and change merges, not for release merges.
  - `docs/guide/how/merge-approval.md`: one paragraph. orch saves each merge before it moves a branch. When orch stops or a close fails after the merge, the next start or pass finishes it from that record: the unit is closed once and its events are published once.
  - `changelog.d/+beads-orch-un4i.changed.md`: release merges and resolution merges run through the one merge service; a merge interrupted by a stop or a failed close is finished at the next start or pass from its saved step.
  - Files: `docs/architecture.md`, `docs/architecture-target.md`, `docs/extending.md`, `docs/guide/how/merge-approval.md`, `changelog.d/+beads-orch-un4i.changed.md`.
  - Verify (unit): the docs-site and mechanism-guide tests pass, and `towncrier build --draft --version 0.0.0` shows the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_mechanism_guide.py && towncrier build --draft --version 0.0.0`

## 9. Integration

- [ ] 9.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate merge-service-rest --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate merge-service-rest --strict`

## Workflow follow-up

- After the first release after this change, check:
  - the outbox holds one `UnitMerged` of the release run per release merge;
  - no plugin `merged` hook ran for it;
  - the tag `v<version>` points at the recorded `main_merge`.
- Over the first two weeks after the release, check the dispatcher log for `recovered: merged into` and `could not close the ticket after the merge`. Report for each case whether the unit was closed once and its `UnitMerged` published once, and whether the `merges` section is empty afterwards.
- Compare the median pass time and the median time from `ready-to-merge` to the close over the week before and the week after the release (`orch metrics`). Report the difference the extra step saves cause.
