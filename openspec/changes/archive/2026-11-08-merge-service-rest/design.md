# Design

## Context

B1 (ADR-0133) and B2 (ADR-0137) built `services.merge.MergeService` and moved five merge kinds onto it. The layer rules of `docs/architecture-target.md` still apply:
- a service imports only `core`, `ports` and `services`, starts no process and touches no file;
- `store` and `adapters` may wrap legacy modules;
- `app` is the composition root.

What B2 left in legacy code (develop `67bf3b8a`):

1. **Release merge** (`pipeline._release_merge`, step 3 of the release). It runs inside `pool.claim` of the release-target and base keys. It checks that the release branch tip is the release commit (`_moved`), that the commit's only parent is the run commit, that the diff stays in the changelog (`_diff_violation`) and that the target is movable. Then it calls `vcs(db).merge_into(branch, rb)`; a failure returns `_fail("merge into <rb> failed (<kind>): <why>")`. It records `rel["main_merge"]` = the target tip.
2. **Merge-back** (`pipeline._release_back`, step 5):
   - The release target's tip must be `main_merge`.
   - Fast path: when the base is an ancestor of the release target and `back` is unset, it merges the release target into the base. A conflict gives `_fail("<base> moved since the release; merge <rb> into <base> by hand, then orch pipeline skip release")`.
   - Otherwise, when the base is not yet in `back`, `_merge_base_into_release` first moves the release branch to the base merge (fast-forward to `main_merge`, `merge_base_into` in `release_worktree`, a diff guard, `move_branch`) and records `back`. Then it merges the release branch into the base. A conflict with a moved base gives `Outcome("wait", "<base> moved during the merge back; merging again")`.
   - No gate runs, no ticket is closed and no event is published.
3. **Resolution merge.** A resolution ticket merges into its change's integration branch through `app.merge.merge_ticket`. `GitMergeEffects.preflight` sets `resolving` when `gitops.resolution_of` finds the record. Then a change in conflict does not hold the merge (only `blocked` does), and the integration sync is skipped. The spec is `ticket-into-change-branch`.
4. **Automatic merge.** `gitops.auto_merge(db, ours, theirs)` runs `git merge --no-commit --no-ff` in an orch-owned detached worktree (`_automerge_worktree`), writes the tree with the conflict markers, and removes the worktree in `finally`. It returns `(tree, conflicted paths)`, or None on any git failure. Only `kinds.merge_resolution_section` calls it.
5. **Recovery.**
   - `loop` startup calls `_finish_merged` → `gitops.finish_merged` for each interrupted ticket that holds no hold label. That function checks with `_merged_into` (a merge commit on the target with the branch tip as a non-first parent). It then calls `app.merge.finish_ticket` or `finish_change` with `what="recovered: "`. False makes the caller reopen the ticket.
   - `change_ready` runs the epilogue for a record left `merged`.
   - `finish_closed_replans` deletes the integration branch of a closed mini-change epic whose branch the base contains.
   - A ticket whose close failed after a live merge gets no retry until the next start.

## Goals / Non-Goals

**Goals:**
- The release merge and the merge-back run through `MergeService.merge` with their own `MergeSpec`, with today's outcomes, texts, tag and log lines.
- The resolution merge has its own kind, and the automatic merge is a Vcs port operation that the service runs.
- Every merge saves its step before the target moves, and one recovery resumes any unit from that step.
- `finish_merged`, `_merged_into`, `loop._finish_merged`, `finish_ticket`, `finish_change`, the `merged` case of `change_ready` and `gitops.auto_merge` are removed. Only the service and the git adapter call `merge_into`.

**Non-Goals:**
- the bug batch's pipeline steps;
- recovery that is not a merge (`_recover_review`, `recover_claim`, reopening interrupted runs);
- the integration conflict episode (`sync_integration`, `_end_episode`, `_create_resolution`);
- the hold decision before the merge queue;
- event versions of change and run units;
- moving `pipeline` release helpers (`_diff_violation`, `_merge_base_into_release`, `release_worktree`) into other modules. Effects call them through the module attribute.

## Decisions

### Decision 1: The release merges are specs with gate scope `none` and no close

- `core.merge.GATE_SCOPES` becomes `("full", "integration", "none")`. With `none`, the service skips `gate.run`. The unchanged-head check and `merge_into` still run.
- `app.merge.release_spec(ctx, rel, kind, source, target)` builds:
  - kind `release-into-release-branch` (source: the release branch, target: the release target) or `release-merge-back` (source: the release target on the fast path, else the release branch; target: the base);
  - checkout `None`, gate scope `none`;
  - sync `none`, or `release` for a merge-back that is not the fast path (Decision 2);
  - approval `accepted=None`. The tip checks stay pre-merge checks, with today's `_moved` texts.
  - `ConflictHandling(retries=0, moved_kind="conflict")`;
  - after-effects with an empty close reason and decision scope `base`.
- `ReleaseMergeEffects`:
  - `check` runs today's checks of each step in today's order;
  - `discarded` writes nothing (no gate ran, so no `gate_discarded` line, as today);
  - `after_close` writes `rel["main_merge"]` or `rel["merged_back"]` (the merge commit) through the run repository (`store/runs.py`).
- `pipeline._release_merge` and `_release_back` call `app.merge.merge_release(ctx, rel, spec)` and map the result to today's `Outcome`:
  - for the main merge, any failure → `_fail("merge into <rb> failed (<kind>): <why>")`;
  - for the merge-back, the fast-path conflict text, the `wait` of a moved base, or the `_fail` text.
- `_release_back` returns `None` at once when `rel["merged_back"]` is set.
- The unit is `UnitRef(RELEASE_RUN, db, <run id>)`.
- The service's epilogue for a spec with an empty close reason:
  - reads no tracker row, removes no label and closes nothing;
  - writes no ticket record;
  - publishes only `UnitMerged` (version 0, so the outbox rule numbers it);
  - then runs `after_close`.

Rejected:
- **A release gate inside the merge.** The release gate already ran on the release commit in `release_worktree` (`_release_commit`). A second gate would add a full test run per release, which is a change of behaviour.
- **Keeping the release merges in `pipeline.py` with their own `merge_into`.** That is the second live sequence migration rule 1 forbids, and the boundary guard would keep an exception.
- **Publishing `UnitClosed` for the release run.** The run is not closed by its merge. Its end is the existing `UnitTransitioned`/`UnitClosed` of the run record (REQ-600).

### Decision 2: Sync rule `release` through `MergeEffects.sync`

`SYNC_RULES` becomes `("base", "integration", "release", "none")`. The service handles `release` like `integration`: it calls `effects.sync(spec)` before the attempt. `ReleaseMergeEffects.sync` runs `pipeline._merge_base_into_release` through the module attribute and returns:
- `SyncOutcome("merged")` when it recorded `back`;
- `SyncOutcome("conflict", paths)` with its failure text kept by the effects.

For `release`, the service returns `MergeResult(False, "", "sync")` on `conflict` or `retry`. `merge_release` turns kind `sync` back into today's `_fail` with the text `_merge_base_into_release` produced (the hand-merge text or the guard text), which `ReleaseMergeEffects` kept.

Rejected:
- **`_merge_base_into_release` in `check`.** It moves the release branch, so it is a sync. A refusal hook that moves branches would hide that from the sequence.
- **Reusing the rule `integration`.** Its texts and kinds (`change`, `moved`) belong to change records; the release texts would need a kind switch inside the service.

### Decision 3: The resolution kind and `MergeService.preview`

`ticket_spec` gives the kind `resolution` when `gitops.resolution_of(db, tid, s)` finds a record. The spec is that of a change member with these differences:
- sync `none`;
- the after-effects of a ticket (close reason `Merged into <integration branch>`, which `_end_episode` reads).

`GitMergeEffects.preflight` holds a `resolution` spec only while the change is `blocked`, and every other spec as today. The `resolving` flag and its branches are removed.

`Vcs.auto_merge(ours, theirs) -> AutoMerge | None` (`AutoMerge(tree: str, paths: tuple[str, ...])`) is added to the port. `GitVcs.auto_merge` holds today's `gitops.auto_merge` body and `_automerge_worktree`: the worktree is confined to the repo's worktree root, no ref moves, and the worktree is removed in `finally`. The fake Vcs returns a configured tree. The contract test covers both.

`MergeService.preview(spec, theirs) -> AutoMerge | None` calls `vcs.auto_merge(f"refs/heads/{spec.target}", theirs)` for a `resolution` spec. For any other kind it returns None. `app.merge.resolution_preview(db, tid, s, theirs)` builds the spec and calls it. `kinds.merge_resolution_section` calls `resolution_preview` instead of `auto_merge` and keeps its texts.

Rejected:
- **Leaving `auto_merge` in `gitops`.** It is a git operation without a contract test, and the candidate names it.
- **A separate resolution service.** The resolution merge is a ticket merge with other checks; a second service would repeat the sequence.

### Decision 4: The merge step is saved before `merge_into`

`core.merge.MergeStep` (frozen) holds:
- `unit: UnitRef`;
- `kind: MergeKind`;
- `source` and `target`;
- `pinned` (the head the gate passed);
- `at` (the time it was written).

`ports.merge.MergeSteps` has `get(unit)`, `put(step)`, `drop(unit)` and `all()`. `store/merges.py` stores the steps in the `state.json` section `merges`, keyed by `str(unit)`, with `schema: 1`. `merges` joins `state._DICT_SECTIONS`, so `save_state` merges it per key like `tickets`.

`MergeService` takes `steps: MergeSteps` as a constructor argument.
- In each attempt, right before `merge_into`, it calls `steps.put(MergeStep(...))`.
- When `merge_into` does not succeed, it calls `steps.drop(unit)`.
- `finish` calls `steps.drop(unit)` as its last step, after `after_close`. For ticket kinds the drop goes into the same save as the record commit. A failed close returns False before the drop, so the step stays.

`app.merge` wires `store.merges.steps(s)`. A failed save is logged and does not stop the merge: the step then only lacks its recovery (`_SafeSteps`, like `_SafeTickets`).

Rejected:
- **Saving the step only after `merge_into`.** The crash window between the moved branch and the save would remain, and it is the window the recovery exists for.
- **Storing the whole `MergeSpec`.** The spec is internal (ADR-0133 "Risks"). Its builders read current records, so the resume rebuilds it from kind and unit (Decision 5).
- **A ticket-record field instead of a section.** Release runs and change epics need the same step, and F2 will give ticket records a state of their own.

### Decision 5: One resume from the stored step

`MergeService.resume(step, spec) -> bool`:
1. `commit = vcs.merge_commit_of(step.pinned, step.target)`. This is the merge commit on the target whose non-first parent is `pinned`, or None.
2. None → `steps.drop(step.unit)`, return False.
3. Otherwise → `finish(step.unit, spec, commit)`, which drops the step on success.

`Vcs.merge_commit_of(tip, target) -> str | None` is the check of `gitops._merged_into` (`rev-list --merges --parents --ancestry-path`), returning the commit.

`app.merge.resume_all(s, *, busy)`:
- iterates `steps.all()`;
- skips a step whose target key `pool.target_key(db, target)` is in `busy`;
- otherwise claims that key without waiting (`pool.claim(..., wait=False)`) and builds the spec for the step's kind:
  - ticket kinds: `ticket_spec`, with `what="recovered: "`;
  - change kinds: `change_spec`;
  - release kinds: `release_spec` from the stored run record;
- calls `resume`. A step whose unit no longer exists (no ticket row, no record) is dropped and logged.

A live merge holds its target key from the gate to the end of its epilogue (ADR-0052). So a step the resume can claim is never one a running job is writing.

Callers:
- `loop` startup calls `resume_all(s, busy=set())` before the interrupted-run loop. That loop no longer calls `_finish_merged`, because a resumed ticket is closed and skipped by its `status != "closed"` check.
- Each pass calls `resume_all(s, busy=<keys held by jobs>)` before `specs.sync_specs`.
- `change_ready` loses its `merged` case: a record left `merged` has a stored step.
- `finish_closed_replans` skips a record whose epic has a stored step. Its two rules stay for epics closed outside orch's merge.

Migration (rule 6 of `docs/architecture-target.md`):
- When the state has no `merges` section, `app.merge.migrate_steps(s, interrupted)` runs once at startup, before `resume_all`. It derives:
  - a ticket step (`pinned` = the ticket branch tip, target `ticket_base`) for each interrupted ticket that `loop` would have passed to `_finish_merged`;
  - a `change-merge` or `bug-batch` step (`pinned` = the integration branch tip, target the base) for each record left `merged`.
- It then writes the section, so it never runs again. This migration is the only place the old ancestry rule survives, as data for one resume.

Rejected:
- **Keeping `finish_merged` beside the step.** Two recoveries for one window; the candidate asks for one.
- **Resuming only at startup.** A failed close in a live process would wait for a restart, and the change records already retry per pass (REQ-641).
- **Trusting a stored commit instead of `merge_commit_of`.** A crash before `merge_into` leaves a step whose target never moved. The check is what tells a merge that happened from one that did not.

### Decision 6: The `merged` hook stays for tickets and changes

`hooks.plugin_hooks` calls `merged` for `UnitMerged` only when the unit kind is `ticket` or `change`. Without this filter a release merge would call plugin hooks with an empty row, which no plugin sees today. Release trigger, notifications, journal and follow-up already ignore a release run's `UnitMerged`: the trigger needs a flagged row, and the others filter by kind or event. The parity of each is checked by a test.

Rejected: **not publishing `UnitMerged` for releases.** The parity matrix and ADR-0119 Decision 3 ask every merge kind to emit exactly one.

### Decision 7: Boundary guard and parity rows

- `tests/unit/test_merge_service_boundary.py`:
  - `ALLOWED_MERGE_INTO` loses `pipeline.py`;
  - `REMOVED_NAMES` adds `finish_merged`, `_merged_into`, `_finish_merged`, `finish_ticket` and `finish_change`;
  - a top-level `auto_merge` function is a finding.
- A call of `MergeSteps.put` or `drop`, or a write of the `merges` section, outside `services/merge.py`, `store/merges.py` and the migration in `app/merge.py` is a finding.
- `tests/unit/test_architecture_parity.py`: `SERVICE_KINDS` holds all eight kinds, and no row keeps its xfail marker.

Rejected: **no guard for the step writes.** A second writer could drop a step a resume needs.

### Invariants

- **Branch moves.** The base and the release target move only by `GitVcs.merge_into`, through the Vcs port. The release branch moves only by `move_branch` in `_merge_base_into_release`, now reached as the `release` sync, as today. `auto_merge` and `merge_commit_of` move no ref.
- **Release widening (AGENTS.md, ADR-0026, ADR-0103).** It is unchanged: the merge of the release commit into the release branch, the merge back, and a new annotated tag `v<version>` created after the main merge. No `-f`, no push, and no existing tag moved.
- **Merges outside the checkout (ADR-0019).** The `auto_merge` worktree stays below the repo's worktree root. No `git merge` runs in a checkout orch does not own.
- **Hooks never stop the loop.** Publishing and hooks are caught as before. A failing resume of one step is logged and the next step is tried.
- **Untrusted data.** Stored steps hold refs and commit ids that orch wrote. `resume_all` rejects a step whose `pinned` is not a 40- or 64-hex id, or whose source or target is not a branch name that the step's spec builder gives for its unit, and logs it. No ticket or agent text becomes a command.

## Risks / Trade-offs

- **[Extra state saves]** One save per merge before `merge_into`, plus one for non-ticket kinds at the end. → Merges are rare compared with passes. The Workflow follow-up compares the median pass time before and after.
- **[A resume racing a live merge]** → A resume runs only under the target key claim, which a live merge holds through its epilogue. The integration test "Target busy" checks that a step whose key is held is not resumed.
- **[Events for the release run]** The outbox grows by one or two entries per release. → They are delivered and pruned like any entry (REQ-586). No subscriber turns them into a notification or hook (Decision 6).
- **[Migration guesses]** The one-time migration uses today's ancestry rule. → It produces the same result as `finish_merged` would have on that start, and runs once.
- **[F1 observation site]** F1 (`flow-engine-shadow`) observes `app.merge.finish_ticket`. → Task 5.2 moves the observation into the resumed ticket epilogue when F1 is merged. When it is not, the task skips that step.
- **[Monkeypatched names]** Tests patching `finish_merged`, `_merged_into`, `auto_merge` or the release helpers move to the new names. → They keep their assertions (migration rule 2).

## Migration Plan

- No `orch.toml` change and no action for workspaces.
- `state.json` gains the section `merges` and the release field `merged_back`. On the first start a missing `merges` section is created and filled by the one-time migration (Decision 5).
- Rollback: an older orch does not read `merges` or `merged_back`. It recovers interrupted tickets with its `finish_merged` again. A release resumed by the newer orch keeps its recorded `main_merge`.

## Open Questions

None.
