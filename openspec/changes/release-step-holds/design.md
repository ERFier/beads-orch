# Design

## Context

Code facts the decisions rely on (`src/beads_orch/pipeline.py`, `gitops.py`, ADR-0026 Decision 6):

- **The run's commit.** `pipeline._begin` sets `entry.commit = rev-parse refs/heads/<base>` when the run starts, that is right after the change merge. The `release` step builds the release commit on `<chore>/release-<version>` from `entry.commit` (`gitops.release_worktree`), so tickets merged into the base later are not part of the release.
- **Step 5, the merge back.** `_release_back` checks that the release branch is at `release.main_merge` and that `movable(db, base, s)`, then calls `merge_into(db, release_branch, base)`. `merge_into` builds the merge with `commit-tree` from the branch's tree, so it needs the target to be an ancestor of the branch (ADR-0019; otherwise kind `conflict`, `target moved`). A moved base therefore always holds with `<base> moved since the release; merge <release_branch> into <base> by hand, then orch pipeline skip release`, even when a three-way merge is clean. ADR-0026 says at step 5 "orch never runs `git merge` itself".
- **Tickets solve the same problem with `ensure_base`.** Before `merge_into`, `gitops.ensure_base` runs `git merge --no-edit refs/heads/<base>` in a checkout orch owns and aborts on a conflict; then the base is an ancestor of the branch. ADR-0019 and ADR-0038 rejected `git merge-tree --write-tree` because it needs git ≥ 2.38.
- **The release diff guard.** `_diff_violation(db, old, new, directory, filename)` returns the first path of `git diff old new` that is not the deletion of a fragment below `directory` or an addition or change of the changelog `filename`.
- **No fragment.** Without `version_command`, `_release_version` reads the fragment types at `entry.commit`; none gives `fail`: `no changelog fragment in <dir>; nothing to release`, a hold.
- **Values.** `values(ctx)` gives `{version}` and `{tag}` from `entry.version` and `entry.tag`, which only a `done` release sets. `render` fails with `{<f>} has no value in this run` on a `null` value, so a `command:` step using `{tag}` holds.
- **Skip.** `_apply_one` handles `skip <step>`: it closes the hold ticket, clears the hold and advances. It does not look at `entry.release`.
- **The release record** `entry.release = {"version", "branch", "commit", "main_merge", "tag"}` is re-checked by `_release_state_ok` (version format, the branch name recomputed, the tag `v<version>`, commit ids).
- **`restart-self`** re-executes orch whenever it runs (unless the process already started after the step was reached); `entry.installed` records that a step changed orch's installation.

Goals: a base that moved during a release no longer holds the merge back unless the merge really conflicts; a change without fragments passes the pipeline without a hold; a skipped release whose tag exists keeps `{version}` and `{tag}`.

Non-goals: releasing from the base tip; holding ticket merges during a release; changing the `version_command` path; skipping plugin or `human:` steps; any change to pushes, tags or the release branch move.

### Requirement numbers

ADR-0044 Decision 5: functional rules go to OpenSpec specs. The three ADDED requirements get ids in spec order and class `spec` in the threat model's Requirement index. At the time of writing the next free ids are REQ-285, REQ-286 and REQ-287 (after REQ-284 of ADR-0049); the ADR assigns them, unless a change merged in between takes them:

| ID | Requirement | Capability |
|---|---|---|
| REQ-285 | The merge back follows a moved base | change-pipeline |
| REQ-286 | A change without fragments releases nothing | change-pipeline |
| REQ-287 | A skipped release keeps its tag | change-pipeline |

## Decisions

### 1. The merge back merges a moved base into the release branch first

Step 5 becomes:

1. Check the release branch tip (`release.main_merge`) and `movable(db, base, s)` as today.
2. Without `release.back`, when the base is an ancestor of the release branch (`git merge-base --is-ancestor`), call `merge_into(db, release_branch, base)` as today. Done.
3. Otherwise bring the base into orch's release branch `<chore>/release-<version>` (called B below), unless the base is already an ancestor of `release.back`:
   1. check that B is at `release.back`, or at `release.commit` when `release.back` is not recorded; otherwise fail with `_moved(...)` as the other tip checks do. When B is at `release.commit`, move it to `release.main_merge` with a compare-and-swap `git update-ref` (a fast-forward: the release commit is a parent of the release merge);
   2. in the orch-owned release worktree (`gitops.release_worktree`, which also reuses B at `release.main_merge` or `release.back`), run `git -c core.hooksPath=/dev/null merge --no-edit refs/heads/<base>`;
   3. on a conflict, abort the merge and fail: `<base> moved since the release and the merge back conflicts in <paths>; merge <release_branch> into <base> by hand, then orch pipeline skip release` (paths through `one_line(clean(...))`, at most five);
   4. check the result with `_diff_violation(db, <the base commit merged>, <new head>, directory, filename)`. A violation resets B to its tip before the merge (compare-and-swap) and fails with `merge back changes <path> outside the changelog`;
   5. record `release.back = <new head>`.
4. Check that B is at `release.back`, then call `merge_into(db, B, base)`. When it returns `conflict` because the base moved again, the step returns `wait` (`<base> moved during the merge back; merging again`) and repeats 3 at the next pass, from `release.back`. Other failure kinds fail as today.

A resume after a hold starts again at 1 with the recorded fields, so the release merge and the tag are never repeated (ADR-0026 Decision 6). The base therefore moves only by the merge commit of `merge_into`. It gains the release merge (so it contains `release_branch`, which the next release's check needs) and nothing else, because the diff guard allows only the changelog paths. No gate runs again: the guard limits the change against the gated base to the changelog file and the deleted fragments, which the release gate does not test. `git merge` runs only in the orch-owned release worktree on orch's own branch, which the AGENTS.md rule ("never runs `git merge` in a checkout it does not own") allows. This amends ADR-0026 Decision 6, step 5, and its sentence "orch never runs `git merge` itself".

Rejected:
- **Hold ticket merges into the base while the release runs** (a scheduler key `target:<db>:<base>` owned by the pipeline). The release builds on `entry.commit`, so the key would have to be held from the change merge through every step before `release`, not only during it. It would block every approved ticket merge for that time, including the release gate.
- **Let `merge_into` accept a target that is not an ancestor.** Every caller relies on its precondition, and the merged tree would need `git merge-tree --write-tree` (git ≥ 2.38, rejected in ADR-0019 and ADR-0038).
- **Release from the base tip at the release step.** It would release tickets that are not part of the change and that the change's review did not cover.
- **Run the full gate on the merge back.** The guard already limits the diff to changelog output; a second full gate costs a full gate run for every moved base.

### 2. A change without fragments releases nothing

Without `version_command`, when `_release_version` finds no fragment at `entry.commit`, the step is `done` with the message `nothing to release: no changelog fragment in <dir>`. It sets `entry.nothing_released = true` and leaves `entry.release`, `entry.version` and `entry.tag` `null`. No gate runs, no branch, merge or tag is made. With `version_command`, the step behaves as today.

Rejected:
- **Keep the hold.** The human can only skip it, and the observed runs show the skip leads to a second hold.
- **Leave out the `release` step for such changes by configuration.** Steps are copied when a run starts, and the configuration cannot know which change has fragments.

### 3. Steps that need a release are skipped in a run that released nothing

In a run with `entry.nothing_released`:
- a `command:<name>` step whose command template names `{version}` or `{tag}` (by the same `string.Formatter().parse` as `render`) is `done` without running, with the message and log line `<step> skipped: nothing released in this run`. A command without these placeholders runs as usual;
- `restart-self` is `done` without a restart when `entry.installed` is false, with `restart-self skipped: nothing installed in this run`.

A `{tag}` without a release in a run that did not release (no `release` step, or a release skipped by a human) still fails with `{tag} has no value in this run`, because that is a configuration or human decision orch should show.

Rejected:
- **Skip any step whose placeholder is `null`.** It would hide a misconfigured command (`{tag}` without a `release` step) that holds today.
- **A per-step `orch.toml` key (`needs_release`).** A new key for a rule the placeholders already express.
- **Skip `restart-self` whenever nothing was installed.** It would change runs that never had a release step; this change keeps it to runs that released nothing.

### 4. A skipped release keeps a tag it made

`orch pipeline skip release` (in `_apply_one`) sets `entry.version` and `entry.tag` from `entry.release` when:
- `_release_state_ok(entry, release)` holds and the record has `tag` and `main_merge`, and
- `git rev-parse -q --verify refs/tags/<tag>^{commit}` in the repo equals `release.main_merge`.

It logs `pipeline <db>: release skipped; keeping <tag> for later steps`. A later `command:` step then runs at the release merge with `{version}` and `{tag}` as after a `done` release. Otherwise the skip is as today and the values stay `null`.

Rejected:
- **Trust the recorded tag without looking at git.** A malformed or forged entry would give a version that was never released.
- **Take the newest tag of the repo.** It may not be this run's release.

### 5. State and compatibility

- `entry.release` may hold `back`, a commit id checked by `_release_state_ok` like `commit` and `main_merge`.
- `entry.nothing_released` is a bool, `false` in `_defaults`, reset by `_begin`, and loaded as `raw.get("nothing_released") is True`.

An entry written by an older orch loads as before. An older orch reading a newer entry ignores the unknown field and the `back` key (`_release_state_ok` checks only known keys). No `orch.toml` key, result-file field, journal field, hook event, kind, label, CLI command, module or dependency is added. `tests/fakes/` does not change.

## Invariants

- **No push, tags only created:** unchanged; Decision 4 only reads a tag.
- **Branch moves only through `merge_into`:** the base moves only by `merge_into`'s compare-and-swap merge commit (Decision 1, step 4). orch's own release branch moves by a compare-and-swap `update-ref` and a merge in its own worktree, as ticket branches do with `ensure_base`. The release branch `main` is not touched by this change.
- **No `git merge` in a checkout orch does not own:** kept; the merge runs in the release worktree orch creates and removes. ADR-0026's stricter "orch never runs `git merge` itself" for the release is amended for step 5.
- **The merge back brings only the release commit:** kept and now checked by the diff guard instead of by the base being unchanged.
- **Hooks never stop the loop:** not touched. Git hooks stay off for the merge (`core.hooksPath=/dev/null`), as for the release commit.

## Risks / Trade-offs

- **The base moves on every pass.** Step 5 then waits and merges again at each pass. Each pass that finds the base unchanged since the merge finishes; a merge into the base needs a ticket merge between two passes, so this ends when merges pause.
- **A real conflict still holds.** For example a ticket that changed a fragment the release deleted. The hold message names the paths; the human merges by hand as today.
- **The release branch gets a merge commit.** `<chore>/release-<version>` stays (as today) and then contains the base merge. It is orch's own branch and never pushed.
- **Fragments merged during the release stay.** A fragment that a ticket added after `entry.commit` is not deleted by the release commit and stays in the base for the next release, as intended.
- **The saving is not measured.** How many holds this removes depends on how often tickets merge between a change merge and its release; the Workflow follow-up checks it.

## Security

- The merged content comes from the base (approved merges) and the release merge (orch's release commit); the diff guard rejects any path other than changelog output, so a crafted branch state cannot bring code into the base through the merge back.
- Conflict paths in the hold message are cleaned and cut like other hold texts (REQ-158).
- Decision 4 uses only values from orch's own state entry after the format checks of `_release_state_ok`, confirmed by the tag object in git; ticket, candidate or agent text never becomes a value.
- The new `git merge` runs with hooks off, so a hook planted in the repo does not run (as REQ-153 (f) for the release commit).
