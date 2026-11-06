# Proposal

## Why

- **Step B3 of the approved rework.** The user approved the architecture rework on 2026-11-05 (~08:20 UTC, ADR-0119). B1 (`beads-orch-ycti`, ADR-0133) and B2 (`beads-orch-ox4y`, ADR-0137, archived 2026-11-06) moved the ticket merges, the change merge, the bug batch merge and the mini change onto `MergeService.merge(unit, MergeSpec)`. They left the release merges, the merge-back, the resolution flow and one generic crash recovery to this step (ADR-0137 "Non-goals"). Migration rule 1 of `docs/architecture-target.md` asks each step to remove the old path it replaces.
- **Code facts (develop `67bf3b8a`, 2026-11-06).**
  - `pipeline.py` is the last module outside `services/merge.py` and `adapters/git.py` that calls `merge_into`: 3 calls. `_release_merge` (lines 2265–2294) merges the release branch into the release target. `_release_back` (lines 2374–2408) merges the release target or the release branch back into the base. `_merge_base_into_release` (lines 2312–2371) first merges a moved base into the release branch. `tests/unit/test_merge_service_boundary.py` allows `pipeline.py` by name ("B3").
  - The resolution ticket merges as a `ticket-into-change-branch` ticket. `GitMergeEffects.preflight` (`app/merge.py`) special-cases it with a `resolving` flag: no integration sync, and only a blocked change holds it. The parity row `resolution` is a strict xfail.
  - `gitops.auto_merge` (lines 3798–3829) builds git's automatic merge as a tree for the resolution review (`kinds.merge_resolution_section`). It is a git operation outside the Vcs port and its contract test.
  - The crash recovery has three special cases:
    - `gitops.finish_merged` (lines 2461–2489, with `_merged_into`, 2448–2458) runs only at startup for interrupted tickets (`loop._finish_merged`, called at 2 sites). It guesses from git ancestry whether a ticket or change epic was merged.
    - `app.merge.change_ready` retries a change record left `merged` at every pass.
    - `gitops.finish_closed_replans` (lines 3391–3417) finishes a mini change whose close landed before its after-effect.
  - A ticket whose close fails after its merge stays open until the next start. A release that stops between `merge_into` and the write of `main_merge` has no record that the merge happened.
  - Tests naming the old functions: `finish_merged`, `_merged_into`, `finish_ticket`, `finish_change`, `auto_merge`, `_release_merge`, `_release_back` or `finish_closed_replans` appear in 12 files (`grep`, 2026-11-06), among them `tests/e2e/test_pipeline_flow.py` (12 lines) and `tests/e2e/test_pipeline_restart.py` (11 lines).

**No saving is claimed.** This change adds one `state.json` save per merge: the merge step is saved before `merge_into`. Dropping the step joins the epilogue's existing save for ticket kinds and adds one save for the other kinds. The resume adds no git call while no step is stored. The Workflow follow-up checks the pass time.

Candidates: beads-orch-un4i

Coverage: beads-orch-un4i full

## What Changes

- **Release merges through the service (REQ-653).**
  - `_release_merge` and `_release_back` build specs with kinds `release-into-release-branch` and `release-merge-back` and run `MergeService.merge`.
  - These specs use the new gate scope `none` (the release gate already ran on the release commit). They do no retry and close nothing.
  - The merge-back of a moved base uses the new sync rule `release` through `MergeEffects.sync`, which wraps `_merge_base_into_release`.
  - The epilogue writes the merge commit into the release run (`main_merge`, and the new `merged_back`). It publishes one `UnitMerged` of the release run. Outcomes, texts, the tag and the log lines stay as before.
- **Resolution merge and automatic merge (REQ-654).**
  - `app.merge.ticket_spec` gives a resolution ticket the kind `resolution`, with sync `none`. The `resolving` flag in `GitMergeEffects.preflight` is removed.
  - `gitops.auto_merge` moves into `GitVcs.auto_merge` behind the Vcs port. `MergeService.preview(spec)` builds the automatic merge of a resolution. `kinds.merge_resolution_section` gets it through `app.merge.resolution_preview`.
- **Persisted merge step (REQ-655).**
  - Before `merge_into`, the service saves a `MergeStep` (unit, kind, source, target, pinned head) through the new `MergeSteps` port into the new `state.json` section `merges`.
  - It drops the step when `merge_into` fails or the epilogue has run. It keeps the step when the close fails.
- **One recovery (REQ-656).**
  - `MergeService.resume(step)` looks for the merge commit of the pinned head on the target (`Vcs.merge_commit_of`). If it finds one, it runs the epilogue of the step's kind with that commit; otherwise it drops the step.
  - `app.merge.resume_all` runs at startup and at the start of every pass. It resumes only steps whose target is free in the merge queue.
  - On the first start, a state without `merges` gets steps derived once from the interrupted tickets and the change records left `merged`.
- **The old paths are removed (REQ-622 modified).**
  - `gitops.finish_merged`, `gitops._merged_into`, `loop._finish_merged`, `app.merge.finish_ticket`, `app.merge.finish_change`, the `merged` case of `change_ready` and `gitops.auto_merge` are removed.
  - `finish_closed_replans` keeps its rules only for epics closed outside orch's merge; a record with a stored step is skipped.
  - Only `services/merge.py` and `adapters/git.py` call `merge_into`.
- **Plugin hook unchanged for users (REQ-584 modified).** `plugin-hooks` calls `merged` only for `UnitMerged` of a ticket or change, so release merges call no hook.
- **Parity matrix (REQ-624 modified).** All eight rows are checks.
- **Docs.** ADR-0140, `docs/architecture.md`, `docs/architecture-target.md` (B3 done), `docs/extending.md` (the `merged` hook), one paragraph in `docs/guide/how/merge-approval.md`, and a `changed` fragment.

**Visible differences.**
- A ticket or change epic whose close failed after its merge is closed at the next pass, not only at the next start. Its events are published once.
- A release stopped between its merge and the write of the result goes on from the merge commit.

New:
- core: `MergeStep`; gate scope `none`; sync rule `release`.
- ports: `MergeSteps`, `Vcs.merge_commit_of`, `Vcs.auto_merge` (with `AutoMerge`).
- services: `MergeService.resume`, `MergeService.preview`.
- store: `store/merges.py`.
- app: `release_spec`, `merge_release`, `ReleaseMergeEffects`, `resolution_preview`, `resume_all`.
- state: the section `merges` (one entry per unit with a merge in flight) and the release-run field `release.merged_back`.

No new `orch.toml` key, CLI command, hook event, Beads label, metadata key, result-file field, journal line type, notification event or dependency. No mechanism is added, so no feature registration changes (proposer rule 7). The existing guide page `merge-approval.md` gets the recovery paragraph.

Out of scope:
- The bug batch's pipeline steps (`pipeline._bug_batch`, `close-candidates` for a batch). They merge nothing.
- The ticket flow's recovery that is not a merge: `loop._recover_review`, `recover_claim` and the reopening of interrupted runs (F2, `beads-orch-r28a`). The release run's own step resume from its record stays as it is.
- The conflict episode of an integration branch (`sync_integration`, `_end_episode`, `_create_resolution`). Only the resolution ticket's merge and its automatic merge move.
- The hold decision before the merge queue (`merge_or_hold`, `hold_for_approval`).
- Event versions of change and run units, which keep the provisional outbox rule.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `merge-service`:
  - ADDED REQ-653: the release merges run through the merge service.
  - ADDED REQ-654: the resolution merge has its own spec, and the service builds its automatic merge.
  - ADDED REQ-655: every merge saves its step before the target moves.
  - ADDED REQ-656: one recovery resumes a unit from its saved merge step.
  - MODIFIED REQ-622: only the service and the git adapter call `merge_into`; the recovery functions are removed.
  - MODIFIED REQ-624: all eight rows of the parity matrix are checks.
- `domain-events`:
  - MODIFIED REQ-584: the `merged` hook runs for `UnitMerged` of a ticket or change only.

## Impact

- **Code:**
  - `core/merge.py`: `MergeStep`, gate scope `none`, sync rule `release`.
  - `ports/merge.py` (`MergeSteps`), `ports/vcs.py` (`merge_commit_of`, `auto_merge`, `AutoMerge`).
  - `adapters/git.py`: `GitVcs.merge_commit_of` (the check of `_merged_into`) and `GitVcs.auto_merge` (from `gitops`).
  - `store/merges.py` and `state.py` (section `merges`).
  - `services/merge.py`: step save and drop, gate scope `none`, sync `release`, an epilogue without a close, `resume` and `preview`.
  - `app/merge.py`: the resolution kind, the release specs and effects, `resolution_preview`, `resume_all` and the one-time step migration. `finish_ticket`, `finish_change` and the `merged` case of `change_ready` are removed.
  - `app/reactions.py` or `hooks.py`: the `merged` hook filter.
  - `pipeline.py`: `_release_merge` and `_release_back` call `app.merge.merge_release`.
  - `gitops.py`: `finish_merged`, `_merged_into`, `auto_merge` and `_automerge_worktree` are removed; `finish_closed_replans` skips records with a stored step.
  - `kinds.py`: the resolution section uses `app.merge.resolution_preview`.
  - `loop.py`: `resume_all` at startup and per pass; `_finish_merged` is removed.
- **In-flight change:** F1 (`flow-engine-shadow`) names `app.merge.finish_ticket` as an observation site. Its observation moves to the resumed epilogue (task 5.2).
- **Tests:**
  - unit: the service's step save, drop, resume and preview with in-memory ports; the release and resolution specs; the parity rows; the boundary guard; the hook filter;
  - integration: `merge_commit_of` and `auto_merge` contract tests against git and the fake; release merges, resume and migration with the fake `bd` and temporary git repos.

  Tests that name the removed functions move to `app.merge.resume_all`, `GitVcs.auto_merge` or `app.merge.merge_release`, unchanged in what they check.
- **Invariants:**
  - Branches move only by `GitVcs.merge_into` (and the release branch by `move_branch` inside the release sync, as today).
  - The release never pushes, never moves an existing tag and creates only `v<version>`.
  - `auto_merge` moves no ref and leaves no checkout.
  - A failing publish or hook is caught and logged.
