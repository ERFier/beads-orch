# ADR-0140: The release merges, the merge-back and the resolution merge run through the merge service; every merge saves its step, and one recovery resumes it

Status: Accepted · Date: 2026-11-06 · Candidate `beads-orch-un4i` · Spec `openspec/changes/merge-service-rest` (capabilities `merge-service` and `domain-events`; ADDED REQ-653 to REQ-656; MODIFIED REQ-622, REQ-624, REQ-584) · Implements [ADR-0119](0119-target-architecture.md) Decision 3 (step B3) for the last three merge kinds `resolution`, `release-into-release-branch` and `release-merge-back`, so every merge kind runs through the service · Amends [ADR-0133](0133-merge-service.md) Decision 4 and [ADR-0137](0137-merge-service-changes.md) Decision 6 (the recovery and the retried change epilogue become the resume of a saved merge step), [ADR-0038](0038-integration-conflicts.md) Decision 4 (the automatic merge of a resolution is `Vcs.auto_merge`, run by `MergeService.preview`) and [ADR-0103](0103-release-pipeline.md) Decision 4 (the release merges run through the merge service, and the run records `merged_back`) · Builds on [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md), [ADR-0026](0026-change-pipeline.md), [ADR-0052](0052-merge-queue.md) and [ADR-0125](0125-ports-tracker-vcs.md) (branches move only through `merge_into`)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0155](0155-merge-resume-drop.md) (D5): resume drops steps of unconfigured repos and mis-keyed entries.

## Context

This is step B3 of the architecture rework. The user approved the rework on 2026-11-05 (~08:20 UTC, ADR-0119). B1 (`beads-orch-ycti`, [ADR-0133](0133-merge-service.md)) and B2 (`beads-orch-ox4y`, [ADR-0137](0137-merge-service-changes.md), archived 2026-11-06) moved the ticket merges, the change merge, the bug batch merge and the mini change onto `MergeService.merge(unit, MergeSpec)`. They left the release merges, the merge-back, the resolution flow and one generic crash recovery to this step (ADR-0137 "Non-goals"). Migration rule 1 of `docs/architecture-target.md` asks each step to remove the old path it replaces.

The layer rules of `docs/architecture-target.md` still apply: a service imports only `core`, `ports` and `services`, starts no process and touches no file; `store` and `adapters` may wrap legacy modules; `app` is the composition root.

Facts behind this decision (proposal "Why", develop `67bf3b8a`, 2026-11-06):

- `pipeline.py` is the last module outside `services/merge.py` and `adapters/git.py` that calls `merge_into`: 3 calls. `_release_merge` (lines 2265–2294) merges the release branch into the release target. `_release_back` (lines 2374–2408) merges the release target or the release branch back into the base. `_merge_base_into_release` (lines 2312–2371) first merges a moved base into the release branch. `tests/unit/test_merge_service_boundary.py` allows `pipeline.py` by name ("B3").
- The resolution ticket merges as a `ticket-into-change-branch` ticket. `GitMergeEffects.preflight` (`app/merge.py`) special-cases it with a `resolving` flag: no integration sync, and only a blocked change holds it. The parity row `resolution` is a strict xfail.
- `gitops.auto_merge` (lines 3798–3829) builds git's automatic merge as a tree for the resolution review (`kinds.merge_resolution_section`). It is a git operation outside the Vcs port and its contract test.
- The crash recovery has three special cases:
  - `gitops.finish_merged` (lines 2461–2489, with `_merged_into`, lines 2448–2458) runs only at startup for interrupted tickets (`loop._finish_merged`, called at 2 sites). It guesses from git ancestry whether a ticket or change epic was merged.
  - `app.merge.change_ready` retries a change record left `merged` at every pass.
  - `gitops.finish_closed_replans` (lines 3391–3417) finishes a mini change whose close landed before its after-effect.
- A ticket whose close fails after its merge stays open until the next start. A release that stops between `merge_into` and the write of `main_merge` has no record that the merge happened.
- Tests naming the old functions: `finish_merged`, `_merged_into`, `finish_ticket`, `finish_change`, `auto_merge`, `_release_merge`, `_release_back` or `finish_closed_replans` appear in 12 files (`grep`, 2026-11-06), among them `tests/e2e/test_pipeline_flow.py` (12 lines) and `tests/e2e/test_pipeline_restart.py` (11 lines).

What B2 left in legacy code, in detail (design "Context"):

1. **Release merge** (`pipeline._release_merge`, step 3 of the release). It runs inside `pool.claim` of the release-target and base keys. It checks that the release branch tip is the release commit (`_moved`), that the commit's only parent is the run commit, that the diff stays in the changelog (`_diff_violation`) and that the target is movable. Then it calls `vcs(db).merge_into(branch, rb)`; a failure returns `_fail("merge into <rb> failed (<kind>): <why>")`. It records `rel["main_merge"]` = the target tip.
2. **Merge-back** (`pipeline._release_back`, step 5). The release target's tip must be `main_merge`. Fast path: when the base is an ancestor of the release target and `back` is unset, it merges the release target into the base; a conflict gives `_fail("<base> moved since the release; merge <rb> into <base> by hand, then orch pipeline skip release")`. Otherwise, when the base is not yet in `back`, `_merge_base_into_release` first moves the release branch to the base merge (fast-forward to `main_merge`, `merge_base_into` in `release_worktree`, a diff guard, `move_branch`) and records `back`; then it merges the release branch into the base. A conflict with a moved base gives `Outcome("wait", "<base> moved during the merge back; merging again")`. No gate runs, no ticket is closed and no event is published.
3. **Resolution merge.** A resolution ticket merges into its change's integration branch through `app.merge.merge_ticket`. `GitMergeEffects.preflight` sets `resolving` when `gitops.resolution_of` finds the record; then a change in conflict does not hold the merge (only `blocked` does), and the integration sync is skipped. The spec is `ticket-into-change-branch`.
4. **Automatic merge.** `gitops.auto_merge(db, ours, theirs)` runs `git merge --no-commit --no-ff` in an orch-owned detached worktree (`_automerge_worktree`), writes the tree with the conflict markers, and removes the worktree in `finally`. It returns `(tree, conflicted paths)`, or None on any git failure. Only `kinds.merge_resolution_section` calls it.
5. **Recovery.** `loop` startup calls `_finish_merged` → `gitops.finish_merged` for each interrupted ticket without a hold label; it checks `_merged_into` (a merge commit on the target with the branch tip as a non-first parent) and calls `app.merge.finish_ticket` or `finish_change` with `what="recovered: "`; False makes the caller reopen the ticket. `change_ready` runs the epilogue for a record left `merged`. `finish_closed_replans` deletes the integration branch of a closed mini-change epic whose branch the base contains. A ticket whose close failed after a live merge gets no retry until the next start.

**No saving is claimed.** This change adds one `state.json` save per merge: the merge step is saved before `merge_into`. Dropping the step joins the epilogue's existing save for ticket kinds and adds one save for the other kinds (change, bug batch, release). The resume adds no git call while no step is stored. The Workflow follow-up compares the median pass time before and after.

**Coverage of the candidate.** `beads-orch-un4i`: full.

Goals: the release merge and the merge-back run through `MergeService.merge` with their own `MergeSpec`, with today's outcomes, texts, tag and log lines; the resolution merge has its own kind, and the automatic merge is a Vcs port operation that the service runs; every merge saves its step before the target moves, and one recovery resumes any unit from that step; `finish_merged`, `_merged_into`, `loop._finish_merged`, `finish_ticket`, `finish_change`, the `merged` case of `change_ready` and `gitops.auto_merge` are removed, and only the service and the git adapter call `merge_into`.

Non-goals: the bug batch's pipeline steps (`pipeline._bug_batch`, `close-candidates` for a batch; they merge nothing); recovery that is not a merge (`loop._recover_review`, `recover_claim`, reopening interrupted runs; F2, `beads-orch-r28a`); the release run's own step resume from its record; the integration conflict episode (`sync_integration`, `_end_episode`, `_create_resolution`); the hold decision before the merge queue (`merge_or_hold`, `hold_for_approval`); event versions of change and run units, which keep the provisional outbox rule; moving the `pipeline` release helpers (`_diff_violation`, `_merge_base_into_release`, `release_worktree`) into other modules (effects call them through the module attribute).

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/merge-service-rest`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/merge-service-rest). The ids are the reserved ones. Their index lines in the security requirements are a follow-up of the security architect.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-653 | The release merges run through the merge service | merge-service | ADDED |
| REQ-654 | The resolution merge has its own spec and the service builds its automatic merge | merge-service | ADDED |
| REQ-655 | Every merge saves its step before the target moves | merge-service | ADDED |
| REQ-656 | One recovery resumes a unit from its saved merge step | merge-service | ADDED |
| REQ-622 | The old ticket merge path is removed and one epilogue remains (only the service and `adapters/git.py` call `merge_into`; `finish_merged`, `_merged_into`, `finish_ticket` and `finish_change` are removed) | merge-service | MODIFIED |
| REQ-624 | The parity matrix checks the ticket merge kinds (all eight rows are checks) | merge-service | MODIFIED |
| REQ-584 | Plugin hooks are a subscriber of the outbox (`merged` runs for `UnitMerged` of a ticket or change only) | domain-events | MODIFIED |

## Decision

### Decision 1: The release merges are specs with gate scope `none` and no close

- `core.merge.GATE_SCOPES` becomes `("full", "integration", "none")`. With `none`, the service skips `gate.run`. The unchanged-head check and `merge_into` still run.
- `app.merge.release_spec(ctx, rel, kind, source, target)` builds:
  - kind `release-into-release-branch` (source: the release branch, target: the release target) or `release-merge-back` (source: the release target on the fast path, else the release branch; target: the base);
  - checkout `None`, gate scope `none`;
  - sync `none`, or `release` for a merge-back that is not the fast path (Decision 2);
  - approval `accepted=None`; the tip checks stay pre-merge checks, with today's `_moved` texts;
  - `ConflictHandling(retries=0, moved_kind="conflict")`;
  - after-effects with an empty close reason and decision scope `base`.
- `ReleaseMergeEffects`:
  - `check` runs today's checks of each step in today's order;
  - `discarded` writes nothing (no gate ran, so no `gate_discarded` line, as today);
  - `after_close` writes `rel["main_merge"]` or `rel["merged_back"]` (the merge commit) through the run repository (`store/runs.py`).
- `pipeline._release_merge` and `_release_back` call `app.merge.merge_release(ctx, rel, spec)` and map the result to today's `Outcome`: for the main merge, any failure → `_fail("merge into <rb> failed (<kind>): <why>")`; for the merge-back, the fast-path conflict text, the `wait` of a moved base, or the `_fail` text.
- `_release_back` returns `None` at once when `rel["merged_back"]` is set.
- The unit is `UnitRef(RELEASE_RUN, db, <run id>)`.
- The service's epilogue for a spec with an empty close reason reads no tracker row, removes no label, closes nothing and writes no ticket record; it publishes only `UnitMerged` (version 0, so the outbox rule numbers it) and then runs `after_close`.

Rejected:

- **A release gate inside the merge.** The release gate already ran on the release commit in `release_worktree` (`_release_commit`). A second gate would add a full test run per release, which is a change of behaviour.
- **Keeping the release merges in `pipeline.py` with their own `merge_into`.** That is the second live sequence migration rule 1 forbids, and the boundary guard would keep an exception.
- **Publishing `UnitClosed` for the release run.** The run is not closed by its merge. Its end is the existing `UnitTransitioned`/`UnitClosed` of the run record (REQ-600).

### Decision 2: Sync rule `release` through `MergeEffects.sync`

`core.merge.SYNC_RULES` becomes `("base", "integration", "release", "none")`. The service handles `release` like `integration`: it calls `effects.sync(spec)` before the attempt. `ReleaseMergeEffects.sync` runs `pipeline._merge_base_into_release` through the module attribute and returns `SyncOutcome("merged")` when it recorded `back`, or `SyncOutcome("conflict", paths)` with its failure text kept by the effects.

For `release`, the service returns `MergeResult(False, "", "sync")` on `conflict` or `retry`. `merge_release` turns kind `sync` back into today's `_fail` with the text `_merge_base_into_release` produced (the hand-merge text or the guard text), which `ReleaseMergeEffects` kept.

Rejected:

- **`_merge_base_into_release` in `check`.** It moves the release branch, so it is a sync. A refusal hook that moves branches would hide that from the sequence.
- **Reusing the rule `integration`.** Its texts and kinds (`change`, `moved`) belong to change records; the release texts would need a kind switch inside the service.

### Decision 3: The resolution kind and `MergeService.preview`

`app.merge.ticket_spec` gives the kind `resolution` when `gitops.resolution_of(db, tid, s)` finds a record. The spec is that of a change member with two differences: sync `none`, and the after-effects of a ticket (close reason `Merged into <integration branch>`, which `_end_episode` reads).

`GitMergeEffects.preflight` holds a `resolution` spec only while the change is `blocked`, and every other spec as today. The `resolving` flag and its branches are removed.

`Vcs.auto_merge(ours, theirs) -> AutoMerge | None` (`AutoMerge(tree: str, paths: tuple[str, ...])`) is added to the port. `GitVcs.auto_merge` holds today's `gitops.auto_merge` body and `_automerge_worktree`: the worktree is confined to the repo's worktree root, no ref moves, and the worktree is removed in `finally`. The fake Vcs returns a configured tree. The contract test covers both.

`MergeService.preview(spec, theirs) -> AutoMerge | None` calls `vcs.auto_merge(f"refs/heads/{spec.target}", theirs)` for a `resolution` spec and returns None for any other kind. `app.merge.resolution_preview(db, tid, s, theirs)` builds the spec and calls it. `kinds.merge_resolution_section` calls `resolution_preview` instead of `auto_merge` and keeps its texts.

Rejected:

- **Leaving `auto_merge` in `gitops`.** It is a git operation without a contract test, and the candidate names it.
- **A separate resolution service.** The resolution merge is a ticket merge with other checks; a second service would repeat the sequence.

### Decision 4: The merge step is saved before `merge_into`

`core.merge.MergeStep` (frozen) holds `unit: UnitRef`, `kind: MergeKind`, `source`, `target`, `pinned` (the head the gate passed) and `at` (the time it was written, Z form).

`ports.merge.MergeSteps` has `get(unit)`, `put(step)`, `drop(unit)` and `all()`. `store/merges.py` stores the steps in the `state.json` section `merges`, keyed by `str(unit)`, with `schema: 1`. `merges` joins `state._DICT_SECTIONS`, so `save_state` merges it per key like `tickets`.

`MergeService` takes `steps: MergeSteps` as a constructor argument:

- in each attempt, right before `merge_into`, it calls `steps.put(MergeStep(...))`;
- when `merge_into` does not succeed, it calls `steps.drop(unit)`;
- `finish` calls `steps.drop(unit)` as its last step, after `after_close`. For ticket kinds the drop goes into the same save as the record commit. A failed close returns False before the drop, so the step stays.

`app.merge` wires `store.merges.steps(s)`. A failed save is logged and does not stop the merge: the step then only lacks its recovery (`_SafeSteps`, like `_SafeTickets`).

Rejected:

- **Saving the step only after `merge_into`.** The crash window between the moved branch and the save would remain, and it is the window the recovery exists for.
- **Storing the whole `MergeSpec`.** The spec is internal (ADR-0133 "Risks"). Its builders read current records, so the resume rebuilds it from kind and unit (Decision 5).
- **A ticket-record field instead of a section.** Release runs and change epics need the same step, and F2 will give ticket records a state of their own.

### Decision 5: One resume from the stored step

`MergeService.resume(step, spec) -> bool`:

1. `commit = vcs.merge_commit_of(step.pinned, step.target)`: the merge commit on the target whose non-first parent is `pinned`, or None;
2. None → `steps.drop(step.unit)`, return False;
3. otherwise → `finish(step.unit, spec, commit)`, which drops the step on success.

`Vcs.merge_commit_of(tip, target) -> str | None` is the check of `gitops._merged_into` (`rev-list --merges --parents --ancestry-path`), returning the commit.

`app.merge.resume_all(s, *, busy)`:

- iterates `steps.all()`;
- skips a step whose target key `pool.target_key(db, target)` is in `busy`;
- otherwise claims that key without waiting (`pool.claim(..., wait=False)`) and builds the spec for the step's kind: ticket kinds `ticket_spec` with `what="recovered: "`; change kinds `change_spec`; release kinds `release_spec` from the stored run record;
- calls `resume`. A step whose unit no longer exists (no ticket row, no record) is dropped and logged.

A live merge holds its target key from the gate to the end of its epilogue ([ADR-0052](0052-merge-queue.md)). So a step the resume can claim is never one a running job is writing.

Callers:

- `loop` startup calls `resume_all(s, busy=set())` before the interrupted-run loop. That loop no longer calls `_finish_merged`, because a resumed ticket is closed and skipped by its `status != "closed"` check.
- Each pass calls `resume_all(s, busy=<keys held by jobs>)` before `specs.sync_specs`.
- `change_ready` loses its `merged` case: a record left `merged` has a stored step.
- `finish_closed_replans` skips a record whose epic has a stored step. Its two rules stay for epics closed outside orch's merge.

Migration (rule 6 of `docs/architecture-target.md`): when the state has no `merges` section, `app.merge.migrate_steps(s, interrupted)` runs once at startup, before `resume_all`. It derives a ticket step (`pinned` = the ticket branch tip, target `ticket_base`) for each interrupted ticket that `loop` would have passed to `_finish_merged`, and a `change-merge` or `bug-batch` step (`pinned` = the integration branch tip, target the base) for each record left `merged`. It then writes the section, so it never runs again. This migration is the only place the old ancestry rule survives, as data for one resume.

Rejected:

- **Keeping `finish_merged` beside the step.** Two recoveries for one window; the candidate asks for one.
- **Resuming only at startup.** A failed close in a live process would wait for a restart, and the change records already retry per pass (REQ-641).
- **Trusting a stored commit instead of `merge_commit_of`.** A crash before `merge_into` leaves a step whose target never moved. The check is what tells a merge that happened from one that did not.

Amended by [ADR-0155](0155-merge-resume-drop.md) (2026-11-08): a step of a db that is not configured, and an entry stored under a key other than its unit, are dropped and logged before any claim and any git call.

### Decision 6: The `merged` hook stays for tickets and changes

`hooks.plugin_hooks` calls `merged` for `UnitMerged` only when the unit kind is `ticket` or `change`. Without this filter a release merge would call plugin hooks with an empty row, which no plugin sees today. Release trigger, notifications, journal and follow-up already ignore a release run's `UnitMerged`: the trigger needs a flagged row, and the others filter by kind or event. The parity of each is checked by a test.

Rejected: **not publishing `UnitMerged` for releases.** The parity matrix and ADR-0119 Decision 3 ask every merge kind to emit exactly one.

### Decision 7: Boundary guard and parity rows

- `tests/unit/test_merge_service_boundary.py`:
  - `ALLOWED_MERGE_INTO` loses `pipeline.py`;
  - `REMOVED_NAMES` adds `finish_merged`, `_merged_into`, `_finish_merged`, `finish_ticket` and `finish_change`;
  - a top-level `auto_merge` function is a finding;
  - a call of `MergeSteps.put` or `drop`, or a write of the `merges` section, outside `services/merge.py`, `store/merges.py` and the migration in `app/merge.py` is a finding.
- `tests/unit/test_architecture_parity.py`: `SERVICE_KINDS` holds all eight kinds, and no row keeps its xfail marker.

Rejected: **no guard for the step writes.** A second writer could drop a step a resume needs.

### What this amends

- [ADR-0119](0119-target-architecture.md) Decision 3: implemented for `resolution`, `release-into-release-branch` and `release-merge-back` (B3). With B1 and B2, every merge kind runs through the service.
- [ADR-0133](0133-merge-service.md) Decision 4: `gitops.finish_merged` no longer calls `finish`; the recovery is `MergeService.resume` of a saved merge step (Decision 5), at start and at every pass. ADR-0133 carries an amendment note.
- [ADR-0137](0137-merge-service-changes.md) Decision 6: `change_ready` loses its `merged` case; a record left `merged` is finished by the resume of its saved step (Decision 5). ADR-0137 carries an amendment note.
- [ADR-0038](0038-integration-conflicts.md) Decision 4: the automatic merge of a resolution is `Vcs.auto_merge`, run by `MergeService.preview` (Decision 3); `gitops.auto_merge` is removed. The resolution merge has its own kind `resolution`. ADR-0038 carries an amendment note.
- [ADR-0103](0103-release-pipeline.md) Decision 4: the release merge (sub-step 3) and the merge back (sub-step 5) run through the merge service (Decisions 1 and 2), and the run records `merged_back`. ADR-0103 carries an amendment note.

## Invariants

- **Branch moves.** The base and the release target move only by `GitVcs.merge_into`, through the Vcs port. The release branch moves only by `move_branch` in `_merge_base_into_release`, now reached as the `release` sync, as today. `auto_merge` and `merge_commit_of` move no ref.
- **Release widening (AGENTS.md, [ADR-0026](0026-change-pipeline.md), [ADR-0103](0103-release-pipeline.md)).** Unchanged: the merge of the release commit into the release branch, the merge back, and a new annotated tag `v<version>` created after the main merge. No `-f`, no push, and no existing tag moved.
- **Merges outside the checkout ([ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md)).** The `auto_merge` worktree stays below the repo's worktree root. No `git merge` runs in a checkout orch does not own.
- **Hooks never stop the loop.** Publishing and hooks are caught as before. A failing resume of one step is logged and the next step is tried.
- **Untrusted data.** Stored steps hold refs and commit ids that orch wrote. `resume_all` rejects a step whose `pinned` is not a 40- or 64-hex id, or whose source or target is not a branch name that the step's spec builder gives for its unit, and logs it. No ticket or agent text becomes a command.
- **Compatibility.** `orch.toml`, the result file, the hook names and arguments, the notification events and texts, the journal line types, the results of `do_merge` and the release step's outcomes, texts, tag and log lines are unchanged.

## Consequences and risks

- **Two visible differences.**
  - A ticket or change epic whose close failed after its merge is closed at the next pass, not only at the next start. Its events are published once. `docs/guide/how/merge-approval.md` gets one paragraph on it.
  - A release stopped between its merge and the write of the result goes on from the merge commit: the run records it as `main_merge` (or `merged_back`), the next release pass creates the tag on it, and the target gets no second merge.
- **[Extra state saves]** One save per merge before `merge_into`, plus one for non-ticket kinds at the end. → Merges are rare compared with passes. The Workflow follow-up compares the median pass time before and after.
- **[A resume racing a live merge]** → A resume runs only under the target key claim, which a live merge holds through its epilogue. The integration test "Target busy" checks that a step whose key is held is not resumed.
- **[Events for the release run]** The outbox grows by one or two entries per release. → They are delivered and pruned like any entry (REQ-586). No subscriber turns them into a notification or hook (Decision 6).
- **[Migration guesses]** The one-time migration uses today's ancestry rule. → It produces the same result as `finish_merged` would have on that start, and runs once.
- **[F1 observation site]** F1 (`flow-engine-shadow`) observes `app.merge.finish_ticket`. → Task 5.2 moves the observation into the resumed ticket epilogue when F1 is merged. When it is not, the task skips that step.
- **[Monkeypatched names]** Tests patching `finish_merged`, `_merged_into`, `auto_merge` or the release helpers move to `app.merge.resume_all`, `GitVcs.auto_merge`, `app.merge.resolution_preview` or `app.merge.merge_release`. → They keep their assertions (migration rule 2).
- **Security.** No new subprocess kind, push, tag, input or plugin-loading path; `auto_merge` keeps today's git commands and worktree confinement; stored steps are validated before a resume. The threat-model and requirement-index lines are the security architect's follow-up.

## Migration plan

- No `orch.toml` change and no action for workspaces. No new `orch.toml` key, CLI command, hook event, Beads label, metadata key, result-file field, journal line type, notification event or dependency.
- `state.json` gains the section `merges` (one entry per unit with a merge in flight) and the release-run field `merged_back`. On the first start a missing `merges` section is created and filled by the one-time migration (Decision 5), then never derived again.
- **Rollback:** an older orch does not read `merges` or `merged_back`. It recovers interrupted tickets with its `finish_merged` again. A release resumed by the newer orch keeps its recorded `main_merge`.

## Implementation guidance

Tickets follow `openspec/changes/merge-service-rest/tasks.md`. Modules and signatures:

- `core/merge.py`: `GATE_SCOPES = ("full", "integration", "none")`; `SYNC_RULES = ("base", "integration", "release", "none")`; frozen `MergeStep(unit: UnitRef, kind: MergeKind, source: str, target: str, pinned: str, at: str)`; unknown scopes and rules still raise `ValueError`.
- `ports/merge.py`: `MergeSteps` protocol with `get(unit: UnitRef) -> MergeStep | None`, `put(step: MergeStep) -> None`, `drop(unit: UnitRef) -> None`, `all() -> list[MergeStep]`. `ports/vcs.py`: frozen `AutoMerge(tree: str, paths: tuple[str, ...])`, `Vcs.merge_commit_of(tip: str, target: str) -> str | None`, `Vcs.auto_merge(ours: str, theirs: str) -> AutoMerge | None`.
- `adapters/git.py`: `GitVcs.merge_commit_of` (the `rev-list --merges --parents --ancestry-path` check of `_merged_into`, returning the commit); `GitVcs.auto_merge` (the body of `gitops.auto_merge` and `_automerge_worktree`, confined to the worktree root, no ref moved, worktree removed in `finally`, None on any git failure). The fake Vcs in `tests/fakes/vcs.py` returns a configured merge commit and tree.
- `store/merges.py`: `steps(s) -> MergeSteps` over the `merges` section, keyed by `str(unit)`, `schema: 1`. `state.py`: `_DICT_SECTIONS` gains `merges`.
- `services/merge.py`: constructor argument `steps: MergeSteps`; `steps.put` right before `merge_into`, `steps.drop` after a failed `merge_into` and as the last step of `finish`; gate scope `none` skips `gate.run`; sync rule `release` calls `effects.sync` and returns `MergeResult(False, "", "sync")` on `conflict` or `retry`; an empty close reason gives the epilogue without a close (only `UnitMerged`, then `after_close`); `resume(step: MergeStep, spec: MergeSpec) -> bool`; `preview(spec: MergeSpec, theirs: str) -> AutoMerge | None`.
- `app/merge.py`: `release_spec(ctx, rel, kind, source, target) -> MergeSpec`; `ReleaseMergeEffects` (`check`, `sync`, `discarded`, `after_close`); `merge_release(ctx, rel, spec) -> MergeResult`; `ticket_spec` gives `resolution`; `GitMergeEffects.preflight` without `resolving`; `resolution_preview(db, tid, s, theirs) -> AutoMerge | None`; `resume_all(s, *, busy: set[str]) -> None`; `migrate_steps(s, interrupted) -> None`; `_SafeSteps`. `finish_ticket`, `finish_change` and the `merged` case of `change_ready` are removed.
- `hooks.py` (or `app/reactions.py`): `plugin_hooks` calls `merged` only for `UnitMerged` of kind `ticket` or `change`.
- `pipeline.py`: `_release_merge` and `_release_back` call `app.merge.merge_release` and map the result to today's `Outcome`; `_release_back` returns `None` when `rel["merged_back"]` is set.
- `gitops.py`: `finish_merged`, `_merged_into`, `auto_merge` and `_automerge_worktree` are deleted; `finish_closed_replans` skips records with a stored step. `kinds.py`: `merge_resolution_section` uses `app.merge.resolution_preview`. `loop.py`: `migrate_steps` and `resume_all` at startup, `resume_all` per pass before `specs.sync_specs`; `_finish_merged` deleted.
- Error paths: a failed step save is logged and the merge goes on; a failed `merge_into` drops the step and returns today's kind and text; a failed close keeps the step, logs, returns False and publishes nothing; a resume whose target has no merge commit drops the step and leaves the unit to its normal recovery; a step with an invalid `pinned`, branch or missing unit is dropped and logged; a resume exception is logged and the next step is tried; a release sync conflict returns kind `sync` and `merge_release` restores today's `_fail` text; `auto_merge` returns None on any git failure and the review section says `The automatic merge could not be built.`
- Tests: `tests/unit/test_merge_spec.py`, `tests/unit/test_merge_store.py` (new), `tests/unit/test_state.py`, `tests/unit/test_merge_service.py` (step save, drop, resume, preview, gate scope `none`, sync `release` with in-memory ports), `tests/unit/test_app_merge_specs.py` (release and resolution specs), `tests/unit/test_architecture_parity.py` and `tests/unit/test_merge_service_boundary.py` (Decision 7), the hook filter test, `tests/integration/test_contract_vcs.py` (`merge_commit_of` and `auto_merge` for adapter and fake), integration tests of the release merges, the resume and the migration with the fake `bd` and temporary git repos. `tests/e2e/test_flow.py`, `tests/e2e/test_pipeline_flow.py`, `tests/e2e/test_pipeline_restart.py` and `tests/e2e/test_release_pipeline_flow.py` pass unchanged in what they check.
- Docs in the same change: `docs/architecture.md`, `docs/architecture-target.md` (B3 done), `docs/extending.md` (the `merged` hook), one paragraph in `docs/guide/how/merge-approval.md`, and a `changed` fragment.
