# Design

## Context

B1 (ADR-0133) built `services.merge.MergeService` and moved the two ticket merges onto it. The layer rules of `docs/architecture-target.md` still apply:
- a service imports only `core`, `ports` and `services`, starts no process and touches no file;
- `store` and `adapters` may wrap legacy modules;
- `app` is the composition root.

What B1 left in legacy code (develop `b328097a`):

1. `gitops.do_merge` handles a change epic itself. It waits while a resolution ticket of the change is open (`change`), refuses open sub-tickets (`children`), prepares the decision record with scope `base` (`env`), then calls `_merge_change`.
2. `_merge_change(db, tid, s, epic_issue, rec, decided, approved)` runs at most two attempts. Each attempt:
   - runs `sync_integration` (`conflict` → kind `change`, `retry` → `moved`, text `Merging <base> into <name> did not finish (<state>).`);
   - after a sync that merged, accepts orch's own base merge on the decided tip (`_base_merge_on`);
   - creates a detached worktree `_change_worktree(db, name)` at the integration branch;
   - pins its head and checks it against the accepted tip (`approval-moved`/`moved`);
   - gates with `_gate_of(..., merge=True, scope="full", changed_base=refs/heads/<base>)` (`gate`/`env`);
   - checks that the branch did not move (`moved`);
   - calls `vcs(db).merge_into` with the epic's review trailers;
   - removes the worktree in `finally`, logging `<key>: temporary worktree <p> not removed: <e>`;
   - on a moved base, journals `gate_discarded` and retries once.
3. `_finish_change_merge` writes `merged()`, calls `decisions.promote_change`, runs `app.merge.finish_change` (the service's epilogue with the test budget as `before_close`), then writes `finished()` and deletes the branch. When the close fails, it returns False and the record stays `merged`.
4. `specs._change_merge(s, repo, k, why)`: without an integration branch → `_finish`. `pending` → wait. `merged` → `_finish(..., "Change merged into <base>")`, which closes the epic without events and marks the folder done. Otherwise it records `merge_pending`, sets the epic's branch to the integration branch, logs `<k>: all tickets merged into <branch> → change merge` and calls `merge_or_hold`.
5. Mini change (ADR-0105 Decision 3): the replanned ticket merges as `ticket-into-base`. `GitMergeEffects.after_close` calls `gitops._finish_replan` for every spec with `finish_replan` (all ticket specs). That function returns early unless the target is the base and a `replan` record with the ticket as epic exists.
6. A bug batch record (`BugBatchRecord`, format `bugs`) takes the same path through `sync_specs` → `_change_merge` → `do_merge` → `_merge_change`.

## Goals / Non-Goals

**Goals:**
- The change merge, the bug batch merge and the mini change run through `MergeService.merge` with their own `MergeSpec`, with today's results, texts, log and journal lines.
- `_merge_change`, `_finish_change_merge`, `_finish_replan` and `specs._change_merge` are removed. One sequence and one epilogue remain.
- `specs._finish` keeps only the folder bookkeeping of a repo without integration branches.

**Non-Goals:**
- release merges, merge-back, the resolution flow and one generic recovery (B3);
- the bug batch's pipeline steps;
- the hold decision before the merge queue (`merge_or_hold`, `hold_for_approval`);
- event versions of change units;
- moving `gitops` helpers (`sync_integration`, `_change_worktree`, `_test_budget`) into other modules. Adapters and effects call them through the module attribute.

## Decisions

### Decision 1: The change-level merges are specs on the one sequence

`gitops.do_merge` keeps its signature. For a change epic it raises `ValueError` for a base that may not move, as today, and then calls `app.merge.merge_change(db, tid, s, rec, decided=..., approved=...)`. That function builds the change spec (Decision 4) and runs `MergeService.merge`. The epic's pre-merge checks become `GitMergeEffects.check` for the change kinds, in today's order: resolution wait (`change`), open sub-tickets (`children`), decision record with scope `base` (`env`).

Rejected:
- Keeping `_merge_change` as a thin wrapper that calls the service steps one by one. That is the second live sequence migration rule 1 forbids.
- A separate `ChangeMergeService`. The sequence would drift from the ticket merge, which is what ADR-0119 Decision 3 removes.

### Decision 2: Sync rule `integration` through `MergeEffects.sync`

`core.merge.SYNC_RULES` becomes `("base", "integration", "none")`. For `integration`, the service calls `effects.sync(spec) -> SyncOutcome` before each attempt:
- `conflict` returns kind `change`;
- `retry` returns kind `moved`;
- both use the text `Merging <target> into <source> did not finish (<state>).`;
- `merged` enables the base-merge-on-accepted check that the `base` rule already uses.

`GitMergeEffects.sync` calls `gitops.sync_integration(db, rec, s)` through the module attribute and reads the current record first.

Rejected: putting the integration sync behind `Vcs.sync`. `sync_integration` writes the change record's conflict state, files or hands over resolution tickets and labels the epic. Those are tracker and state effects, not VCS operations, and a Vcs fake could not show them.

### Decision 3: A temporary detached checkout per attempt through `Vcs.detached`

`MergeSpec` gains `detached: bool = False`. With `detached`, each attempt opens `with vcs.detached(spec.source) as path:`. The pinned head, the approval check and the gate use `path`. The unchanged-head check and `merge_into` follow inside the same block, as today. The checkout is removed when the block ends, also when the gate fails or `merge_into` raises. The epilogue runs after the block, as `_finish_change_merge` runs after the `finally` today.

`Vcs.detached(branch) -> AbstractContextManager[Path]` is added to the port. `GitVcs.detached` uses `gitops._change_worktree` (confined to the repo's worktree root). It removes a stale checkout first, runs `git worktree add --detach`, and on exit runs `git worktree remove --force`. A failed removal is logged as `<db>: temporary worktree <p> not removed: <e>`. The fake Vcs gives a temporary directory. The Vcs contract test covers both.

Rejected:
- Creating the checkout in `MergeEffects`. A checkout is a git operation that the Vcs contract test must cover for both the adapter and the fake.
- One checkout for both attempts. After a resync the second attempt must gate the new tip; today a fresh checkout guarantees that.

### Decision 4: The specs of the change-level kinds

`app.merge.change_spec(db, tid, s, rec, *, decided, approved, what="")` builds:
- kind `bug-batch` for a `BugBatchRecord`, otherwise `change-merge`;
- source: the stored integration branch; target: the base; checkout `None`; `detached = True`;
- scope `full`, sync `integration`, the approval policy from `decided`/`approved`;
- after-effects: close reason `Change merged into <base>`, decision scope `base`, the change key, `change_merge = True`, `what` `"<what>change <name> "`.

The kind is data only: the bug batch and the change merge run the same steps. `GitMergeEffects` for these kinds:
- `before_close`: write `merged()` on the record, call `decisions.promote_change`, register the epic's decision, and run the test budget (`_test_budget`, which returns early when the record holds a result);
- `after_close`: write `finished()` and delete the integration branch with `git branch -D`, logging `<key>: could not delete <branch>: <stderr>` on failure.

`app.merge.ticket_spec` gives the kind `mini-change` when the target is the base and `gitops.replan_record_of(db, tid, s, held=True)` finds a record. Its `after_close` writes `finished()` on that record and deletes its integration branch, as `_finish_replan` does today, then removes the ticket's worktree. `AfterEffects.finish_replan` is removed. The crash recovery `finish_ticket` builds the same spec.

Rejected:
- Keeping the `finish_replan` flag on every ticket spec. Every ticket merge would keep looking up a `replan` record, and the parity row `mini-change` would have no spec of its own.
- A spec field holding the record. The spec stays plain data (ADR-0133 Decision 2); the effects read the record by its key.

### Decision 5: The bug batch merge moves with the change merge

ADR-0133 listed bug batches under B3. Their merge into the base is `_merge_change`, so removing `_merge_change` moves it. The `bug-batch` parity row becomes a check. B3 keeps the bug batch's pipeline steps. ADR-0137 amends the "Non-goals" of ADR-0133 accordingly.

Rejected: keeping `_merge_change` for bug batches until B3. There would be two live change-merge sequences, which migration rule 1 forbids.

### Decision 6: Start and retry in `app.merge.change_ready`; `specs._finish` for repos without integration branches

`specs.sync_specs` calls `specs._finish(s, repo, k, why)` when the record has no integration branch. Otherwise it calls `app.merge.change_ready(s, repo, k)`:
- `pending`: nothing (waits for approval or a human);
- `merged`: the service's `finish` with the change spec and the base tip;
- otherwise: record `merge_pending`, set the epic's ticket branch, log `<k>: all tickets merged into <branch> → change merge`, then `gitops.merge_or_hold`. These are today's steps in today's order.

`MergeService.finish` reads the tracker row first, as today. When the row's status is `closed`, it skips the close, the transition and the events, and runs `before_close` and `after_close`. A record left `merged` with a closed epic is then marked done and its branch deleted, and nothing is published (today `specs._finish` publishes nothing either). For an open epic, the retry closes it and publishes `UnitMerged` and `UnitClosed` once. Today these events are lost after a failed close. Ticket recovery never reaches this case, because `finish_merged` returns False for a closed ticket.

`specs._finish` loses its `change_merge` check, because a change merge never reaches it.

Rejected:
- Keeping the `merged` case in `specs._finish`. That is a second close of a merged change outside the epilogue: the events stay lost and the branch stays.
- Starting the merge inside the service. The start writes the change record and queues the epic for the merge queue job, which owns the target key (ADR-0052). The service runs only inside that job.

### Decision 7: Boundary guard and parity rows

- `tests/unit/test_merge_service_boundary.py`:
  - `ALLOWED_MERGE_INTO` loses `gitops.py`;
  - a definition of `_merge_change`, `_finish_change_merge`, `_finish_replan` or `specs._change_merge` is a finding;
  - a close with a reason starting `Change merged into` outside `services/merge.py` is a finding, like `Merged into`.
- `tests/unit/test_architecture_parity.py`: `SERVICE_KINDS` adds `change-merge`, `mini-change` and `bug-batch`. `merge_events` builds their specs with in-memory ports. The other three rows stay strict xfails.

Rejected: no name check for the removed functions. A revived `_merge_change` that only calls the service would pass the `merge_into` check and still be a second entry point.

### Invariants

- **Branch moves.** The base moves only by `GitVcs.merge_into`, through the Vcs port. The integration branch is deleted with `git branch -D` only after its merge or its recorded `merged` state, as today. The detached checkout moves no branch. No push, no tag.
- **Merges outside the checkout (ADR-0019).** The detached checkout lies below the repo's worktree root (`_change_worktree` refuses a path outside it). No `git merge` runs in a checkout orch does not own.
- **Hooks never stop the loop.** The epilogue catches publish errors. The retried epilogue goes through the same bus.
- **Untrusted data.** No ticket or agent text becomes a command. The gate command comes from `gitops.test_cmd` in the gate adapter. Branch names come from the stored record, as today.

## Risks / Trade-offs

- **[Events after a retried close]** A plugin on the `merged` hook now also sees a change whose first close failed. → This is the event that was lost before, published once. The outbox key keeps it from being delivered twice (REQ-581).
- **[Before-close effects run twice on a retry]** → `merged()` and `promote_change` are idempotent, and `_test_budget` returns early when the record holds a result. The decision registration skips a registered decision. Task 4.2 tests a retry for no second test-debt candidate and no second decision.
- **[Monkeypatched names]** Tests that patch `_finish_replan` or call `_merge_change` or `specs._change_merge` move to the new names. → They keep their assertions (migration rule 2).
- **[Context manager in a port]** → `Vcs.detached` is the first port method that returns a context manager. The contract test checks that the checkout exists inside the block and is gone after it, also after an exception.

## Migration Plan

No `orch.toml` change and no action for workspaces. `state.json` keeps its sections and fields. A record left `merged` by an older orch is finished by the new epilogue at the next pass. Rollback: an older orch finishes such a record with `specs._finish` again.

## Open Questions

None.
