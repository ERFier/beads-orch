# ADR-0137: The change merge, the bug batch merge and the mini change run through the merge service; one start and one epilogue for change-level merges

Status: Accepted · Date: 2026-11-06 · Candidate `beads-orch-ox4y` · Spec `openspec/changes/merge-service-changes` (capability `merge-service`; ADDED REQ-639 to REQ-641; MODIFIED REQ-621, REQ-622, REQ-624) · Implements [ADR-0119](0119-target-architecture.md) Decision 3 (step B2) for the change-level merge kinds `change-merge`, `bug-batch` and `mini-change` · Amends [ADR-0133](0133-merge-service.md) "Non-goals" (the bug batch's merge into the base moves in B2) and [ADR-0105](0105-replanned-mini-change.md) Decision 3 (the mini change is finished by the `mini-change` after-effect of the merge service) · Builds on [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md), [ADR-0052](0052-merge-queue.md) and [ADR-0125](0125-ports-tracker-vcs.md) (branches move only through `merge_into`)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0140](0140-merge-service-rest.md) (D6): change_ready loses its merged case; resume of the saved merge step finishes it.

## Context

This is step B2 of the architecture rework. The user approved the rework on 2026-11-05 (~08:20 UTC, ADR-0119). B1 (`beads-orch-ycti`, [ADR-0133](0133-merge-service.md), archived 2026-11-06) moved the two ticket merges onto `MergeService.merge(unit, MergeSpec)` and left the change merge and the mini change to this step (ADR-0133 "Non-goals"). Migration rule 1 of `docs/architecture-target.md` asks each step to remove the old path it replaces.

The layer rules of `docs/architecture-target.md` still apply: a service imports only `core`, `ports` and `services`, starts no process and touches no file; `store` and `adapters` may wrap legacy modules; `app` is the composition root.

Facts behind this decision (proposal "Why", develop `b328097a`, 2026-11-06):

- `gitops._merge_change` (lines 2556–2632) is a second copy of the service's loop: base sync of the integration branch (`sync_integration`), a temporary detached worktree, pinned head, approval check, full gate, unchanged-head check, `merge_into`, one retry when the base moved. It is the last `merge_into` caller outside `services/merge.py`, `adapters/git.py` and `pipeline.py`, and `tests/unit/test_merge_service_boundary.py` allows it by name ("B2").
- `gitops._finish_change_merge` (lines 2635–2651) wraps the service's epilogue with the record writes `merged()`/`finished()`, `decisions.promote_change` and `git branch -D`.
- `specs._change_merge` (lines 599–617) starts a change merge (records `merge_pending`, sets the epic's branch, calls `merge_or_hold`). For a record left `merged` it calls `specs._finish`, which closes the epic a second way. That happens when the epilogue's close failed: the record stays `merged`, and `specs._finish` then closes the epic with `Change merged into <base>`, publishes no event and leaves the integration branch in place.
- The mini change ([ADR-0105](0105-replanned-mini-change.md)) merges as an ordinary `ticket-into-base` merge. Every ticket spec carries `AfterEffects.finish_replan = True`, so every ticket merge into the base looks up a `replan` record in `gitops._finish_replan` (lines 3491–3503) after its close.
- A bug batch's merge into the base runs through the same `_merge_change` (`sync_specs` → `_change_merge` for format `bugs`). ADR-0133 placed bug batches in B3, but removing `_merge_change` moves their merge with it.
- Tests naming the old functions: `_merge_change` in 2 files besides the boundary test (`tests/unit/test_gitops.py`, `tests/integration/test_review_record.py`), `specs._change_merge` in 1 (`tests/integration/test_test_budget.py`), `specs._finish` in 2, `_finish_replan` in 1 (monkeypatched in `tests/integration/test_req_replan_mini_change_edges.py`).

What B1 left in legacy code, in detail (design "Context"):

1. `gitops.do_merge` handles a change epic itself: it waits while a resolution ticket of the change is open (`change`), refuses open sub-tickets (`children`), prepares the decision record with scope `base` (`env`), then calls `_merge_change`.
2. `_merge_change(db, tid, s, epic_issue, rec, decided, approved)` runs at most two attempts. Each attempt runs `sync_integration` (`conflict` → kind `change`, `retry` → `moved`, text `Merging <base> into <name> did not finish (<state>).`); after a sync that merged, accepts orch's own base merge on the decided tip (`_base_merge_on`); creates a detached worktree `_change_worktree(db, name)` at the integration branch; pins its head and checks it against the accepted tip (`approval-moved`/`moved`); gates with `_gate_of(..., merge=True, scope="full", changed_base=refs/heads/<base>)` (`gate`/`env`); checks that the branch did not move (`moved`); calls `vcs(db).merge_into` with the epic's review trailers; removes the worktree in `finally`, logging `<key>: temporary worktree <p> not removed: <e>`; on a moved base journals `gate_discarded` and retries once.
3. `_finish_change_merge` writes `merged()`, calls `decisions.promote_change`, runs `app.merge.finish_change` (the service's epilogue with the test budget as `before_close`), then writes `finished()` and deletes the branch. When the close fails, it returns False and the record stays `merged`.
4. `specs._change_merge(s, repo, k, why)`: without an integration branch → `_finish`; `pending` → wait; `merged` → `_finish(..., "Change merged into <base>")`; otherwise it records `merge_pending`, sets the epic's branch to the integration branch, logs `<k>: all tickets merged into <branch> → change merge` and calls `merge_or_hold`.
5. The mini change: `GitMergeEffects.after_close` calls `gitops._finish_replan` for every spec with `finish_replan` (all ticket specs); it returns early unless the target is the base and a `replan` record with the ticket as epic exists.
6. A bug batch record (`BugBatchRecord`, format `bugs`) takes the same path through `sync_specs` → `_change_merge` → `do_merge` → `_merge_change`.

**No saving is claimed.** The change adds no process start, `bd` call or git call on the success path. A change merge still creates one temporary detached worktree per attempt.

**Coverage of the candidate.** `beads-orch-ox4y`: full.

Goals: the change merge, the bug batch merge and the mini change run through `MergeService.merge` with their own `MergeSpec`, with today's results, texts, log and journal lines; `_merge_change`, `_finish_change_merge`, `_finish_replan` and `specs._change_merge` are removed, so one sequence and one epilogue remain; `specs._finish` keeps only the folder bookkeeping of a repo without integration branches.

Non-goals: release merges, the merge-back, the resolution flow and one generic crash recovery (B3, `beads-orch-un4i`; `gitops.finish_merged` and `gitops.finish_closed_replans` keep their recovery rules, only their calls of the removed functions change); the bug batch's pipeline steps (`pipeline._bug_batch`, `close-candidates` for a batch); the hold decision before the merge queue (`merge_or_hold`, `hold_for_approval`); event versions of change units, which keep the provisional outbox rule; moving `gitops` helpers (`sync_integration`, `_change_worktree`, `_test_budget`) into other modules (adapters and effects call them through the module attribute).

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/merge-service-changes`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/merge-service-changes). The ids are the reserved ones of capability `merge-service`. Their index lines in the security requirements are a follow-up of the security architect.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-639 | The change merge runs through the merge service | merge-service | ADDED |
| REQ-640 | A MergeSpec describes the change-level merges | merge-service | ADDED |
| REQ-641 | The change merge starts and finishes in one place | merge-service | ADDED |
| REQ-621 | A MergeSpec describes each ticket merge kind (the replanned ticket of a mini change gets its own kind `mini-change`) | merge-service | MODIFIED |
| REQ-622 | The old ticket merge path is removed and one epilogue remains (no change merge outside the service; the four removed names stay removed) | merge-service | MODIFIED |
| REQ-624 | The parity matrix checks the ticket merge kinds (five rows are checks) | merge-service | MODIFIED |

## Decision

### Decision 1: The change-level merges are specs on the one sequence

`gitops.do_merge` keeps its signature and results. For a change epic it raises `ValueError` for a base that may not move, as today, and then calls `app.merge.merge_change(db, tid, s, rec, decided=..., approved=...)`. That function builds the change spec (Decision 4) and runs `MergeService.merge`. The epic's pre-merge checks become `GitMergeEffects.check` for the change kinds, in today's order: resolution wait (`change`), open sub-tickets (`children`), decision record with scope `base` (`env`).

Rejected:

- **Keeping `_merge_change` as a thin wrapper that calls the service steps one by one.** That is the second live sequence migration rule 1 forbids.
- **A separate `ChangeMergeService`.** The sequence would drift from the ticket merge, which is what ADR-0119 Decision 3 removes.

### Decision 2: Sync rule `integration` through `MergeEffects.sync`

`core.merge.SYNC_RULES` becomes `("base", "integration", "none")`. For `integration`, the service calls `effects.sync(spec) -> SyncOutcome` before each attempt:

- `conflict` returns kind `change`;
- `retry` returns kind `moved`;
- both use the text `Merging <target> into <source> did not finish (<state>).`;
- `merged` enables the base-merge-on-accepted check that the `base` rule already uses.

`GitMergeEffects.sync` reads the current record first and calls `gitops.sync_integration(db, rec, s)` through the module attribute.

Rejected: **putting the integration sync behind `Vcs.sync`.** `sync_integration` writes the change record's conflict state, files or hands over resolution tickets and labels the epic. Those are tracker and state effects, not VCS operations, and a Vcs fake could not show them.

### Decision 3: A temporary detached checkout per attempt through `Vcs.detached`

`MergeSpec` gains `detached: bool = False`. With `detached`, each attempt opens `with vcs.detached(spec.source) as path:`. The pinned head, the approval check and the gate use `path`. The unchanged-head check and `merge_into` follow inside the same block, as today. The checkout is removed when the block ends, also when the gate fails or `merge_into` raises. The epilogue runs after the block, as `_finish_change_merge` runs after the `finally` today.

`Vcs.detached(branch: str) -> AbstractContextManager[Path]` is added to the port. `GitVcs.detached` uses `gitops._change_worktree` (confined to the repo's worktree root): it removes a stale checkout first, runs `git worktree add --detach`, and on exit runs `git worktree remove --force`. A failed removal is logged as `<db>: temporary worktree <p> not removed: <e>`. The fake Vcs gives a temporary directory. The Vcs contract test covers both.

Rejected:

- **Creating the checkout in `MergeEffects`.** A checkout is a git operation that the Vcs contract test must cover for both the adapter and the fake.
- **One checkout for both attempts.** After a resync the second attempt must gate the new tip; today a fresh checkout guarantees that.

### Decision 4: The specs of the change-level kinds

`app.merge.change_spec(db, tid, s, rec, *, decided, approved, what="") -> MergeSpec` builds:

- kind `bug-batch` for a `BugBatchRecord`, otherwise `change-merge`;
- source: the stored integration branch; target: the base; checkout `None`; `detached = True`;
- scope `full`, sync `integration`, the approval policy from `decided`/`approved`;
- after-effects: close reason `Change merged into <base>`, decision scope `base`, the change key, `change_merge = True`, `what` `"<what>change <name> "`.

The kind is data only: the bug batch and the change merge run the same steps. `GitMergeEffects` for these kinds:

- `before_close`: write `merged()` on the record, call `decisions.promote_change`, register the epic's decision, and run the test budget (`_test_budget`, which returns early when the record holds a result);
- `after_close`: write `finished()` and delete the integration branch with `git branch -D`, logging `<key>: could not delete <branch>: <stderr>` on failure.

`app.merge.ticket_spec` gives the kind `mini-change` when the target is the base and `gitops.replan_record_of(db, tid, s, held=True)` finds a record. Its `after_close` writes `finished()` on that record and deletes its integration branch, as `_finish_replan` does today, then removes the ticket's worktree. `AfterEffects.finish_replan` is removed. The crash recovery `finish_ticket` builds the same spec.

Rejected:

- **Keeping the `finish_replan` flag on every ticket spec.** Every ticket merge would keep looking up a `replan` record, and the parity row `mini-change` would have no spec of its own.
- **A spec field holding the record.** The spec stays plain data (ADR-0133 Decision 2); the effects read the record by its key.

### Decision 5: The bug batch merge moves with the change merge

ADR-0133 listed bug batches under B3. Their merge into the base is `_merge_change`, so removing `_merge_change` moves it. The `bug-batch` parity row becomes a check. B3 keeps the bug batch's pipeline steps. This ADR amends the "Non-goals" of ADR-0133 accordingly.

Rejected: **keeping `_merge_change` for bug batches until B3.** There would be two live change-merge sequences, which migration rule 1 forbids.

### Decision 6: Start and retry in `app.merge.change_ready`; `specs._finish` for repos without integration branches

`specs.sync_specs` calls `specs._finish(s, repo, k, why)` when the record has no integration branch. Otherwise it calls `app.merge.change_ready(s, repo, k)`:

- `pending`: nothing (waits for approval or a human);
- `merged`: the service's `finish` with the change spec and the base tip;
- otherwise: record `merge_pending`, set the epic's ticket branch, log `<k>: all tickets merged into <branch> → change merge`, then `gitops.merge_or_hold`. These are today's steps in today's order.

`MergeService.finish` reads the tracker row first, as today. When the row's status is `closed`, it skips the close, the transition and the events, and runs `before_close` and `after_close`. A record left `merged` with a closed epic is then marked done and its branch deleted, and nothing is published (today `specs._finish` publishes nothing either). For an open epic, the retry closes it and publishes `UnitMerged` and `UnitClosed` once. Today these events are lost after a failed close. Ticket recovery never reaches this case, because `finish_merged` returns False for a closed ticket.

`specs._finish` loses its `change_merge` check, because a change merge never reaches it.

Rejected:

- **Keeping the `merged` case in `specs._finish`.** That is a second close of a merged change outside the epilogue: the events stay lost and the branch stays.
- **Starting the merge inside the service.** The start writes the change record and queues the epic for the merge queue job, which owns the target key ([ADR-0052](0052-merge-queue.md)). The service runs only inside that job.

*Amendment 2026-11-06:* amended by [ADR-0140](0140-merge-service-rest.md) Decision 5: `change_ready` loses its `merged` case; a record left `merged` is finished by the resume of its saved merge step.

### Decision 7: Boundary guard and parity rows

- `tests/unit/test_merge_service_boundary.py`:
  - `ALLOWED_MERGE_INTO` loses `gitops.py`;
  - a definition of `_merge_change`, `_finish_change_merge`, `_finish_replan` or `specs._change_merge` is a finding;
  - a close with a reason starting `Change merged into` outside `services/merge.py` is a finding, like `Merged into`.
- `tests/unit/test_architecture_parity.py`: `SERVICE_KINDS` adds `change-merge`, `mini-change` and `bug-batch`. `merge_events` builds their specs with in-memory ports. The rows `resolution`, `release-into-release-branch` and `release-merge-back` stay strict xfails for B3.

Rejected: **no name check for the removed functions.** A revived `_merge_change` that only calls the service would pass the `merge_into` check and still be a second entry point.

### What this amends

- [ADR-0119](0119-target-architecture.md) Decision 3: implemented for `change-merge`, `bug-batch` and `mini-change` (B2). B3 (`beads-orch-un4i`) adds the release merges, the merge-back and the resolution flow as specs.
- [ADR-0133](0133-merge-service.md) "Non-goals": the bug batch's merge into the base moves in B2 (Decision 5); its pipeline steps stay in B3. ADR-0133 carries an amendment note.
- [ADR-0105](0105-replanned-mini-change.md) Decision 3: the mini change is finished by the `mini-change` after-effect of the merge service (Decision 4), no longer after `_after_merge` by `_finish_replan`. ADR-0105 carries an amendment note.

## Invariants

- **Branch moves.** The base moves only by `GitVcs.merge_into`, through the Vcs port. The integration branch is deleted with `git branch -D` only after its merge or its recorded `merged` state, as today. The detached checkout moves no branch. No push, no tag.
- **Merges outside the checkout ([ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md)).** The detached checkout lies below the repo's worktree root (`_change_worktree` refuses a path outside it). No `git merge` runs in a checkout orch does not own.
- **Hooks never stop the loop.** The epilogue catches publish errors. The retried epilogue goes through the same bus.
- **Untrusted data.** No ticket or agent text becomes a command. The gate command comes from `gitops.test_cmd` in the gate adapter. Branch names come from the stored record, as today.
- **Compatibility.** `orch.toml`, the result file, the hook names and arguments, the notification events and texts, the journal line types and the results of `do_merge` are unchanged.

## Consequences and risks

- **One visible difference.** Today a change whose epilogue close failed is later closed by `specs._finish` without events, and its integration branch stays. After this change the retried change epilogue runs the one epilogue: `UnitMerged` and `UnitClosed` of the change are published once (so the `merged` plugin hook and the merge notification run), and the integration branch is deleted, as the requirement "The integration branch is removed after the change merge" asks. `docs/guide/how/integration-branches.md` gets one sentence on it.
- **Events after a retried close.** A plugin on the `merged` hook now also sees a change whose first close failed. This is the event that was lost before, published once. The outbox key keeps it from being delivered twice (REQ-581).
- **Before-close effects run twice on a retry.** `merged()` and `promote_change` are idempotent, `_test_budget` returns early when the record holds a result, and the decision registration skips a registered decision. A test of a retry checks for no second test-debt candidate and no second decision.
- **Monkeypatched names.** Tests that patch `_finish_replan` or call `_merge_change` or `specs._change_merge` move to the new names and keep their assertions (migration rule 2).
- **Context manager in a port.** `Vcs.detached` is the first port method that returns a context manager. The contract test checks that the checkout exists inside the block and is gone after it, also after an exception.
- **Security.** No new subprocess kind, push, tag, input or plugin-loading path; the detached checkout uses the same `git worktree add --detach`/`remove --force` as today. The threat-model and requirement-index lines are the security architect's follow-up.

## Migration plan

No `orch.toml` change and no action for workspaces. `state.json` keeps its sections and fields. A record left `merged` by an older orch is finished by the new epilogue at the next pass (epic closed and events published once if it is still open; record done and integration branch deleted in both cases). No new `orch.toml` key, CLI command, hook event, Beads label, metadata key, result-file field, state field, journal line type, notification event or dependency.

**Rollback:** an older orch finishes such a record with `specs._finish` again.

## Implementation guidance

Tickets follow `openspec/changes/merge-service-changes/tasks.md`. Modules and signatures:

- `core/merge.py`: `SYNC_RULES = ("base", "integration", "none")`; `MergeSpec.sync: Literal["base", "integration", "none"]`; `MergeSpec.detached: bool = False`; `AfterEffects.finish_replan` removed; `MergeKind` values `change-merge`, `bug-batch` and `mini-change` used.
- `ports/merge.py`: `MergeEffects.sync(spec: MergeSpec) -> SyncOutcome`. `ports/vcs.py`: `Vcs.detached(branch: str) -> AbstractContextManager[Path]`.
- `adapters/git.py`: `GitVcs.detached` over `gitops._change_worktree` (module attribute at call time); stale checkout removed first; `git worktree add --detach`; `git worktree remove --force` on exit; failed removal logged as `<db>: temporary worktree <p> not removed: <e>`. The fake Vcs in `tests/fakes` yields a temporary directory and removes it on exit.
- `services/merge.py`: sync rule `integration` calls `effects.sync` per attempt (Decision 2); `detached` wraps pin, approval check, gate, unchanged-head check and `merge_into` in `with self.vcs.detached(spec.source) as path:` (Decision 3); `finish` skips close, transition and events for a tracker row with status `closed` and still runs `before_close` and `after_close` (Decision 6).
- `app/merge.py`: `change_spec(db, tid, s, rec, *, decided, approved, what="") -> MergeSpec` (Decision 4); `ticket_spec` gives `mini-change` (Decision 4); `GitMergeEffects.check`/`sync`/`before_close`/`after_close` for the change-level kinds; `merge_change(db, tid, s, rec, *, decided, approved) -> MergeResult`; `change_ready(s, repo, k) -> ChangeUnit` (Decision 6, returns what `specs._change_merge` returned); `finish_change` used by `change_ready` and `gitops.finish_merged`.
- `gitops.py`: `do_merge` hands a change epic to `app.merge.merge_change`; `finish_merged` calls `app.merge.finish_change`; `_merge_change`, `_finish_change_merge` and `_finish_replan` are deleted. `specs.py`: `_change_merge` deleted; `sync_specs` calls `app.merge.change_ready`; `_finish` loses its `change_merge` check.
- Error paths: a refused base raises `ValueError` before the spec is built; a resolution wait, open sub-ticket or decision-record failure returns `change`/`children`/`env`; a sync `conflict` returns `change`, `retry` returns `moved`, with the text `Merging <target> into <source> did not finish (<state>).`; an approval mismatch, gate failure or moved target returns today's kind and text; a gate or `merge_into` exception still removes the detached checkout; a failed close leaves the record `merged`, logs, returns False and publishes nothing; a failed branch deletion is logged and the merge still counts as done.
- Tests: `tests/unit/test_merge_service.py` (integration sync, detached checkout, closed-unit epilogue with in-memory ports), `tests/unit/test_app_merge_specs.py` (`change_spec`, `bug-batch`, `mini-change`), `tests/integration/test_contract_vcs.py` (`detached` for adapter and fake, also after an exception), `tests/unit/test_architecture_parity.py` and `tests/unit/test_merge_service_boundary.py` (Decision 7). `tests/unit/test_gitops.py`, `tests/integration/test_review_record.py`, `tests/integration/test_test_budget.py` and `tests/integration/test_req_replan_mini_change_edges.py` move to `do_merge`, `app.merge.change_ready` and the mini-change effect and keep their assertions. `tests/e2e/test_flow.py` passes unchanged.
- Docs in the same change: `docs/architecture.md` (the change merge path), `docs/architecture-target.md` (B2 done), one sentence in `docs/guide/how/integration-branches.md` on the retried change epilogue, and a `changed` fragment.
