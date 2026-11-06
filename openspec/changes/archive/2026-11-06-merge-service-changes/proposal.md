# Proposal

## Why

- **Step B2 of the approved rework.** The user approved the architecture rework on 2026-11-05 (~08:20 UTC, ADR-0119). B1 (`beads-orch-ycti`, ADR-0133, archived 2026-11-06) moved the two ticket merges onto `MergeService.merge(unit, MergeSpec)` and left the change merge and the mini change to this step (ADR-0133 "Non-goals"). Migration rule 1 of `docs/architecture-target.md` asks each step to remove the old path it replaces.
- **Code facts (develop `b328097a`, 2026-11-06).**
  - `gitops._merge_change` (lines 2556–2632) is a second copy of the service's loop: base sync of the integration branch (`sync_integration`), a temporary detached worktree, pinned head, approval check, full gate, unchanged-head check, `merge_into`, one retry when the base moved. It is the last `merge_into` caller outside `services/merge.py`, `adapters/git.py` and `pipeline.py`, and `tests/unit/test_merge_service_boundary.py` allows it by name ("B2").
  - `gitops._finish_change_merge` (lines 2635–2651) wraps the service's epilogue with the record writes `merged()`/`finished()`, `decisions.promote_change` and `git branch -D`.
  - `specs._change_merge` (lines 599–617) starts a change merge (records `merge_pending`, sets the epic's branch, calls `merge_or_hold`). For a record left `merged` it calls `specs._finish`, which closes the epic a second way. That happens when the epilogue's close failed: the record stays `merged`, `specs._finish` then closes the epic with `Change merged into <base>`, publishes no event and leaves the integration branch in place.
  - The mini change (ADR-0105) merges as an ordinary `ticket-into-base` merge. Every ticket spec carries `AfterEffects.finish_replan = True`, so every ticket merge into the base looks up a `replan` record in `gitops._finish_replan` (lines 3491–3503) after its close.
  - A bug batch's merge into the base runs through the same `_merge_change` (`sync_specs` → `_change_merge` for format `bugs`). ADR-0133 placed bug batches in B3, but removing `_merge_change` moves their merge with it.
  - Tests naming the old functions: `_merge_change` in 2 files besides the boundary test (`tests/unit/test_gitops.py`, `tests/integration/test_review_record.py`), `specs._change_merge` in 1 (`tests/integration/test_test_budget.py`), `specs._finish` in 2, `_finish_replan` in 1 (monkeypatched in `tests/integration/test_req_replan_mini_change_edges.py`).

**No saving is claimed.** The change adds no process start, `bd` call or git call on the success path. A change merge still creates one temporary detached worktree per attempt.

Candidates: beads-orch-ox4y

Coverage: beads-orch-ox4y full

## What Changes

- **The change merge runs through the service (REQ-639).**
  - `MergeService.merge` gains the sync rule `integration`. The service then calls `MergeEffects.sync(spec)`, which wraps `sync_integration`, instead of `Vcs.sync`.
  - A spec with `detached = True` gets a temporary detached checkout of its source for each attempt, through the new `Vcs.detached(branch)`. The pinned head and the gate use that checkout, and it is removed after the attempt, also on failure.
  - Kinds, texts, log lines and journal lines stay those of `_merge_change`.
- **Specs for the change-level merges (REQ-640, REQ-621 modified).**
  - `app.merge.change_spec` builds the full spec of a change epic: kind `change-merge`, or `bug-batch` for a bug batch record; source the integration branch; target the base; scope `full`; sync `integration`; `detached`; decision scope `base`.
  - The replanned ticket of an open mini change that merges into the base gets kind `mini-change`. Its after-effect finishes the `replan` record and deletes the integration branch. `AfterEffects.finish_replan` is removed, so no other ticket merge looks up a `replan` record.
- **Start and finish in one place (REQ-641).**
  - `specs.sync_specs` hands a finished folder with an integration branch to `app.merge.change_ready`. That function records the pending change merge and queues the epic, as `specs._change_merge` does today.
  - A record left `merged` by a failed close is finished by the service's epilogue at the next pass: the epic is closed, the events are published once, the record is done and the integration branch is deleted. When the epic is already closed, the epilogue closes nothing and publishes nothing.
  - `specs._finish` keeps only the folder bookkeeping of a repo without integration branches.
- **The old paths are removed (REQ-622 modified).** `gitops._merge_change`, `gitops._finish_change_merge`, `gitops._finish_replan` and `specs._change_merge` are deleted. `gitops.do_merge` keeps its signature and results and hands a change epic to `app.merge.merge_change`. `gitops.finish_merged` calls `app.merge.finish_change`. The boundary test allows `merge_into` only in `services/merge.py`, `adapters/git.py` and `pipeline.py`, and fails on any of the four removed names.
- **Parity matrix (REQ-624 modified).** The rows `change-merge`, `mini-change` and `bug-batch` become real checks. `resolution`, `release-into-release-branch` and `release-merge-back` stay strict xfails for B3.
- **Docs.** ADR-0137 (implements ADR-0119 Decision 3 for B2; amends ADR-0133 "Non-goals" on bug batches and ADR-0105 Decision 3 on where the mini change is finished), `docs/architecture.md`, `docs/architecture-target.md` (B2 done), one sentence in `docs/guide/how/integration-branches.md` on the retried change epilogue, and a `changed` fragment.

**One visible difference.** Today a change whose epilogue close failed is later closed by `specs._finish` without events, and its integration branch stays. After this change the retry runs the one epilogue: `UnitMerged` and `UnitClosed` of the change are published once (so the `merged` plugin hook and the merge notification run), and the branch is deleted, as REQ "The integration branch is removed after the change merge" asks.

New:
- core: the sync rule `integration` and the `MergeSpec` field `detached`; `AfterEffects.finish_replan` is removed;
- ports: `MergeEffects.sync`, `Vcs.detached`;
- app: `app.merge.merge_change`, `app.merge.change_ready`.

No new `orch.toml` key, CLI command, hook event, Beads label, metadata key, result-file field, state field, journal line type, notification event or dependency. No mechanism is added, so no feature registration changes (proposer rule 7). The existing guide page `integration-branches.md` gets the sentence above.

Out of scope:
- The release merges, the merge-back, the resolution flow and one generic crash recovery (B3, `beads-orch-un4i`). `gitops.finish_merged` and `gitops.finish_closed_replans` keep their recovery rules; only their calls of the removed functions change.
- The bug batch's pipeline steps (`pipeline._bug_batch`, `close-candidates` for a batch). Only its merge into the base moves, because it is the change merge's code.
- The hold decision before the merge queue (`merge_or_hold`, `hold_for_approval`), as in B1.
- Event versions of change units, which keep the provisional outbox rule until their records give a saved version.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `merge-service`:
  - ADDED REQ-639: the change merge runs through the merge service.
  - ADDED REQ-640: a MergeSpec describes the change-level merges.
  - ADDED REQ-641: the change merge starts and finishes in one place.
  - MODIFIED REQ-621: the replanned ticket of a mini change gets its own kind.
  - MODIFIED REQ-622: no change merge outside the service; the removed names stay removed.
  - MODIFIED REQ-624: five rows of the parity matrix are checks.

## Impact

- **Code:**
  - `core/merge.py`: sync rule `integration`, field `detached`, `finish_replan` removed.
  - `ports/merge.py` (`sync`), `ports/vcs.py` (`detached`).
  - `adapters/git.py`: `GitVcs.detached` over `gitops._change_worktree`.
  - `services/merge.py`: the integration sync, the detached checkout, and a `finish` that skips the close and the events for a unit already closed.
  - `app/merge.py`: `change_spec` in full, the `mini-change` kind, `GitMergeEffects` for the change-level kinds, `merge_change` and `change_ready`.
  - `gitops.py`: `do_merge` and `finish_merged` call `app.merge`; `_merge_change`, `_finish_change_merge` and `_finish_replan` are removed.
  - `specs.py`: `_change_merge` is removed; `sync_specs` calls `app.merge.change_ready`; `_finish` serves repos without integration branches only.
- **Tests:** unit tests for the service's integration sync, detached checkout and closed-unit epilogue with in-memory ports; spec-builder tests; the Vcs contract test for `detached`; the parity rows and the boundary guard. The tests that call `_merge_change`, `specs._change_merge` or patch `_finish_replan` move to `do_merge`, `app.merge.change_ready` and the mini-change effect, unchanged in what they check.
- **Invariants:** branches still move only by `GitVcs.merge_into`, through the Vcs port. The integration branch is still deleted with `git branch -D` only after its merge. No push, tag or new subprocess kind. A failing publish is caught and logged.
