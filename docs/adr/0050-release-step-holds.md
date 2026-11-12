# ADR-0050: Release step holds — the merge back follows a moved base, an empty release passes, a skipped release keeps its tag

Status: Accepted · Date: 2026-10-27 · Candidates beads-orch-gjf0, beads-orch-hbro · Spec openspec/changes/release-step-holds · Amends ADR-0026 (Decision 6) · Amended by ADR-0052 (steps 3–5 of release run under the claim; the rejected "hold ticket merges into the base while the release runs" is narrowed to steps 3–5) · Builds on ADR-0019 (merge_into, ensure_base)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0052](0052-merge-queue.md): rejected 'hold ticket merges during release' narrowed: steps 3-5 run under a claim; [ADR-0103](0103-release-pipeline.md) (D1, D2, D3, D4): rules also apply to the release pipeline kind (body note only).

Amended by ADR-0103 (2026-11-03): the rules here (merge back follows a moved base, an empty release passes, a skipped release keeps its tag) apply to the `release` step of the release pipeline kind as well.

## Context

- **A ticket merged into the base during the release holds the pipeline at the merge back.** Seen on 2026-10-27 with orch 0.34.0, after change `needs-human-triage`:
  - the change merged into `develop` at 09:56 (`0f81596`), and the pipeline run took that commit as `entry.commit`;
  - the docs ticket `beads-orch-ywpx` merged into `develop` at 10:28 (`d0b9d0e`);
  - the `release` step built `Release 0.34.0` on `chore/release-0.34.0` from `entry.commit`, merged it into `main` and created tag `v0.34.0` at 10:52;
  - step 5 (`pipeline._release_back`) called `gitops.merge_into(main, develop)`, whose precondition is that `develop` is an ancestor of `main`. It was not, so `merge_into` returned kind `conflict`, and the pipeline held at `release` with `develop moved since the release; merge main into develop by hand, then orch pipeline skip release` (hold ticket `beads-orch-72fq`).

  There was no real conflict: `git merge-tree develop main` was clean (`CHANGELOG.md` and the removed fragments). The supervisor merged `main` into `develop` by hand (`ed49f8e`) and skipped the step. Any ticket merged into the base after the change merge (not only during the release step) causes this hold, because the release builds on `entry.commit`. With `max_parallel > 1` (ADR-0046) ticket merges between a change merge and its release are expected; how often the hold would recur is not measured.
- **A change without a changelog fragment holds the pipeline twice.** Seen on 2026-10-26 with orch 0.29.0: change `change-ticket-tree-test-debt` (tests only, a gate-debt change) merged into `develop` at `ac5941b`.
  - `release` held with `no changelog fragment in changelog.d; nothing to release` (hold ticket `beads-orch-c2ov`);
  - after `orch pipeline skip release`, `command:install` held with `{tag} has no value in this run`, and the supervisor skipped it too.

  A gate-debt change has no user-visible change and so no fragment, so this happens after every such change.
- **A skipped release drops a tag it already made.** On 2026-10-27, after the hold of `beads-orch-72fq`, `orch pipeline skip release` advanced the run without setting `entry.version` and `entry.tag`, although `v0.34.0` existed on the release merge. `command:install` then held with `{tag} has no value in this run` and would have left orch on 0.33.0. The supervisor ran the configured `pipx` install by hand and skipped `command:install`.

This ADR takes the candidates `beads-orch-gjf0` and `beads-orch-hbro`.

Code facts the decisions rely on (`src/beads_orch/pipeline.py`, `gitops.py`, ADR-0026 Decision 6):

- **The run's commit.** `pipeline._begin` sets `entry.commit = rev-parse refs/heads/<base>` when the run starts, right after the change merge. The `release` step builds the release commit on `<chore>/release-<version>` from `entry.commit` (`gitops.release_worktree`), so tickets merged into the base later are not part of the release.
- **Step 5, the merge back.** `_release_back` checks that the release branch is at `release.main_merge` and that `movable(db, base, s)`, then calls `merge_into(db, release_branch, base)`. `merge_into` builds the merge with `commit-tree` from the branch's tree, so it needs the target to be an ancestor of the branch (ADR-0019; otherwise kind `conflict`, `target moved`). A moved base therefore always holds with `<base> moved since the release; merge <release_branch> into <base> by hand, then orch pipeline skip release`, even when a three-way merge is clean. ADR-0026 says at step 5 "orch never runs `git merge` itself".
- **Tickets solve the same problem with `ensure_base`.** Before `merge_into`, `gitops.ensure_base` runs `git merge --no-edit refs/heads/<base>` in a checkout orch owns and aborts on a conflict; then the base is an ancestor of the branch. ADR-0019 and ADR-0038 rejected `git merge-tree --write-tree` because it needs git ≥ 2.38.
- **The release diff guard.** `_diff_violation(db, old, new, directory, filename)` returns the first path of `git diff old new` that is not the deletion of a fragment below `directory` or an addition or change of the changelog `filename` (or a `!`-prefixed message when the diff cannot be read).
- **No fragment.** Without `version_command`, `_release_version` reads the fragment types at `entry.commit`; none gives `fail`: `no changelog fragment in <dir>; nothing to release`, a hold.
- **Values.** `values(ctx)` gives `{version}` and `{tag}` from `entry.version` and `entry.tag`, which only a `done` release sets. `render` fails with `{<f>} has no value in this run` on a `null` value, so a `command:` step using `{tag}` holds.
- **Skip.** `_apply_one` handles `skip <step>`: it closes the hold ticket, clears the hold and advances. It does not look at `entry.release`.
- **The release record** `entry.release = {"version", "branch", "commit", "main_merge", "tag"}` is re-checked by `_release_state_ok` (version format, the branch name recomputed, the tag `v<version>`, commit ids).
- **`restart-self`** re-executes orch whenever it runs (unless the process already started after the step was reached); `entry.installed` records that a step changed orch's installation.

Goals: a base that moved during a release no longer holds the merge back unless the merge really conflicts; a change without fragments passes the pipeline without a hold; a skipped release whose tag exists keeps `{version}` and `{tag}`.

Non-goals: releasing from the base tip; holding ticket merges during a release; changing the `version_command` path; skipping plugin or `human:` steps; any change to pushes, tags or the move of the release branch.

### Requirement numbers

ADR-0044 Decision 5: functional rules go to OpenSpec specs. The three ADDED requirements of `openspec/changes/release-step-holds/specs/change-pipeline/spec.md` get ids in spec order and class `spec` in the threat model's Requirement index (no REQ rows); tests are named `test_req285_…`, `test_req286_…` and `test_req287_…`. REQ-285, REQ-286 and REQ-287 were the next free ids after REQ-284 on `develop` (46a6a5b, 2026-10-27); later tickets read them from here.

| ID | Requirement | Capability |
|---|---|---|
| REQ-285 | The merge back follows a moved base | `change-pipeline` |
| REQ-286 | A change without fragments releases nothing | `change-pipeline` |
| REQ-287 | A skipped release keeps its tag | `change-pipeline` |

## Decision

### 1. The merge back merges a moved base into the release branch first (REQ-285)

Step 5 (`_release_back`) becomes, with B = orch's release branch `<chore>/release-<version>` (`release.branch`) and `rb` = the configured release branch (for example `main`):

1. Check that `rb` is at `release.main_merge` and that `movable(db, base, s)`, as today.
2. Without `release.back`, when the base is an ancestor of `rb` (`git merge-base --is-ancestor refs/heads/<base> refs/heads/<rb>`), call `merge_into(db, rb, base)` as today. Done. This is the "Base did not move" case: no `git merge` runs.
3. Otherwise bring the base into B, unless the base is already an ancestor of `release.back`:
   1. check that B is at `release.back`, or at `release.commit` when `release.back` is not recorded; otherwise fail with `_moved(...)` as the other tip checks do. When B is at `release.commit`, move it to `release.main_merge` with a compare-and-swap `git update-ref refs/heads/<B> <main_merge> <commit>` (a fast-forward: the release commit is a parent of the release merge);
   2. in the orch-owned release worktree (`gitops.release_worktree`, which reuses B when its tip is `release.main_merge` or `release.back`), run `git -c core.hooksPath=/dev/null merge --no-edit refs/heads/<base>`;
   3. on a conflict, read the paths with `gitops.unmerged_paths`, run `git merge --abort` and fail with `<base> moved since the release and the merge back conflicts in <paths>; merge <release_branch> into <base> by hand, then orch pipeline skip release`, where `<paths>` is at most five paths joined by `, ` through `one_line(clean(...))`;
   4. check the result with `_diff_violation(db, <the base commit merged>, <new head>, directory, filename)`. A violation resets B to its tip before the merge (compare-and-swap `update-ref`) and fails with `merge back changes <path> outside the changelog` (a `!` result fails with its message, as in `_release_commit`);
   5. record `release.back = <new head>`.
4. Check that B is at `release.back`, then call `merge_into(db, B, base)`. When it returns `conflict` because the base moved again, the step returns `wait` with `<base> moved during the merge back; merging again` and repeats 3 at the next pass, from `release.back`. Other failure kinds fail as today (`merge into <base> failed (<kind>): <why>`).

A resume after a hold starts again at 1 with the recorded fields, so the release merge and the tag are never repeated (ADR-0026 Decision 6). The base moves only by the merge commit of `merge_into` (compare-and-swap). It gains the release merge (so it contains `rb`, which the next release's check needs) and nothing else, because the diff guard allows only the changelog paths. No gate runs again: the guard limits the change against the gated base to the changelog file and the deleted fragments, which the release gate does not test. `git merge` runs only in the orch-owned release worktree on orch's own branch, which the AGENTS.md rule ("never runs `git merge` in a checkout it does not own", ADR-0019) allows.

This amends ADR-0026 Decision 6, step 5, and its sentence "orch never runs `git merge` itself", which is now limited to: orch runs `git merge` in the release only in the orch-owned release worktree, on `<chore>/release-<version>`, with hooks off. The body of ADR-0026 stays as written; the amendment lives here.

Rejected:

- **Hold ticket merges into the base while the release runs** (a scheduler key `target:<db>:<base>` owned by the pipeline). The release builds on `entry.commit`, so the key would have to be held from the change merge through every step before `release`, not only during it. It would block every approved ticket merge for that time, including the release gate.
- **Let `merge_into` accept a target that is not an ancestor.** Every caller relies on its precondition, and the merged tree would need `git merge-tree --write-tree` (git ≥ 2.38, rejected in ADR-0019 and ADR-0038).
- **Release from the base tip at the release step.** It would release tickets that are not part of the change and that the change's review did not cover.
- **Run the full gate on the merge back.** The guard already limits the diff to changelog output; a second full gate costs a full gate run for every moved base.

### 2. A change without fragments releases nothing (REQ-286)

Without `version_command`, when `_release_version` finds no fragment at `entry.commit`, the `release` step is `done` with the message `nothing to release: no changelog fragment in <dir>`. It sets `entry.nothing_released = true` and leaves `entry.release`, `entry.version` and `entry.tag` `null`. No gate runs, no branch, merge or tag is made. With `version_command`, the step behaves as today. The other two version failures stay holds.

This amends ADR-0026 Decision 6, step 1: no fragment is no longer a hold.

Rejected:

- **Keep the hold.** The human can only skip it, and the observed runs show the skip leads to a second hold.
- **Leave out the `release` step for such changes by configuration.** Steps are copied when a run starts, and the configuration cannot know which change has fragments.

### 3. Steps that need a release are skipped in a run that released nothing (REQ-286)

In a run with `entry.nothing_released`:

- a `command:<name>` step whose command template names `{version}` or `{tag}` (by the same `string.Formatter().parse` as `render`) is `done` without running, with the message and log line `<step> skipped: nothing released in this run`. A command without these placeholders runs as usual;
- `restart-self` is `done` without a restart when `entry.installed` is false, with the message and log line `restart-self skipped: nothing installed in this run`.

A `{tag}` in a run that did not release (no `release` step, or a release skipped by a human without a kept tag) still fails with `{tag} has no value in this run`, because that is a configuration or human decision orch should show.

Rejected:

- **Skip any step whose placeholder is `null`.** It would hide a misconfigured command (`{tag}` without a `release` step) that holds today.
- **A per-step `orch.toml` key (`needs_release`).** A new key for a rule the placeholders already express.
- **Skip `restart-self` whenever nothing was installed.** It would change runs that never had a release step; this change keeps it to runs that released nothing.

### 4. A skipped release keeps a tag it made (REQ-287)

`orch pipeline skip release` (in `_apply_one`) sets `entry.version` and `entry.tag` from `entry.release` when:

- `_release_state_ok(entry, release)` holds and the record has `tag` and `main_merge`, and
- `git rev-parse -q --verify refs/tags/<tag>^{commit}` in the repo (`ref_dir(db)`) equals `release.main_merge`.

It logs `pipeline <db>: release skipped; keeping <tag> for later steps`. A later `command:` step then runs at the release merge with `{version}` and `{tag}` as after a `done` release. Otherwise the skip is as today and the values stay `null`. The tag is only read, never created, moved or deleted.

This amends ADR-0026 Decision 6 for the skip of `release`.

Rejected:

- **Trust the recorded tag without looking at git.** A malformed or forged entry would give a version that was never released.
- **Take the newest tag of the repo.** It may not be this run's release.

### 5. State and compatibility (state for REQ-285 and REQ-286)

- `entry.release` may hold `back`: the merge of the base into B, a commit id checked by `_release_state_ok` like `commit` and `main_merge` (a malformed value gives `state entry malformed: release`, as for the other keys).
- `entry.nothing_released` is a bool, `false` in `_defaults`, reset to `false` by `_begin`, and loaded by `_entry` as `raw.get("nothing_released") is True` (a missing or non-bool value is `false`).

An entry written by an older orch loads as before (`back` absent, `nothing_released` `false`). An older orch reading a newer entry ignores the unknown field and the `back` key (`_release_state_ok` checks only known keys). No `orch.toml` key, result-file field, journal field, hook event, kind, label, CLI command, module or dependency is added. `tests/fakes/` does not change.

Rejected:

- **A `state.json` schema version.** Both fields are additive with a stated default; a version would add a check without a use.

## Invariants

- **No push, tags only created:** unchanged. No tag is moved; Decision 4 only reads a tag.
- **Branch moves only through `merge_into`:** the base moves only by `merge_into`'s compare-and-swap merge commit (Decision 1, step 4). orch's own release branch B moves by a compare-and-swap `update-ref` and a merge in its own worktree, as ticket branches do with `ensure_base`. The release branch `rb` (`main`) is not touched by this change.
- **No `git merge` in a checkout orch does not own:** kept; the merge runs in the release worktree orch creates and removes. ADR-0026's stricter "orch never runs `git merge` itself" for the release is amended for step 5 only.
- **The merge back brings only the release commit:** kept, and now checked by the diff guard instead of by the base being unchanged.
- **Hooks never stop the loop:** not touched. Git hooks stay off for the merge (`core.hooksPath=/dev/null`), as for the release commit.

## Consequences and risks

| Risk | Treatment |
|---|---|
| **The base moves on every pass.** Step 5 then waits and merges again at each pass. | Each pass that finds the base unchanged since the merge finishes; a merge into the base needs a ticket merge between two passes, so this ends when merges pause. |
| **A real conflict still holds,** for example a ticket that changed a fragment the release deleted. | The hold message names the paths (at most five); the human merges by hand as today and skips `release`. |
| **The release branch gets a merge commit.** `<chore>/release-<version>` stays (as today) and then contains the base merge. | It is orch's own branch and never pushed. |
| **Fragments merged during the release stay.** A fragment a ticket added after `entry.commit` is not deleted by the release commit. | It stays in the base for the next release, as intended. |
| **The saving is not measured.** How many holds this removes depends on how often tickets merge between a change merge and its release. | The Workflow follow-up counts the release holds (see Migration). |
| **Requirement id overlap with a parallel change.** | Ids are assigned here as the next free numbers (REQ-285..REQ-287); later tickets read them from this ADR. |

Security (the CP9 mitigation sentence and its check are the next ticket of this change, owned by the security architect; this ADR adds only the three `spec` lines to the Requirement index, and no `security` REQ is derived here, ADR-0044 Decision 5):

- The merged content comes from the base (approved merges) and the release merge (orch's release commit); the diff guard rejects any path other than changelog output, so a crafted branch state cannot bring code into the base through the merge back.
- Conflict paths in the hold message are cleaned and cut like other hold texts (REQ-158).
- Decision 4 uses only values from orch's own state entry after the format checks of `_release_state_ok`, confirmed by the tag object in git; ticket, candidate or agent text never becomes a value.
- The new `git merge` runs with hooks off, so a hook planted in the repo does not run (as REQ-153 (f) for the release commit).

Other consequences:

- Contract surface: new `state.json` pipeline-entry fields `release.back` (commit id) and `nothing_released` (bool, default `false`); changed outputs: the conflict hold `<base> moved since the release and the merge back conflicts in <paths>; merge <release_branch> into <base> by hand, then orch pipeline skip release`, the guard hold `merge back changes <path> outside the changelog`, the wait `<base> moved during the merge back; merging again`, the `release` done message `nothing to release: no changelog fragment in <dir>`, and the log lines `<step> skipped: nothing released in this run`, `restart-self skipped: nothing installed in this run` and `pipeline <db>: release skipped; keeping <tag> for later steps`.
- **No** new `orch.toml` key, result-file field, journal field, hook event, kind, label, prompt placeholder, CLI command, module or dependency.
- Not BREAKING for `orch.toml`, `state.json`, result files or the journal.
- `tests/fakes/` (fake `bd`, fake agent) is unchanged; no new e2e test: every behaviour is one pipeline step over temporary git repos with the fake gate and the fake `bd` (integration), or a state transition (unit).
- One `fixed` changelog fragment for the change (`changelog.d/+release-step-holds.fixed.md`).
- This ADR amends ADR-0026 Decision 6 on three points: step 5 (the merge of a moved base into the release branch, the sentence "orch never runs `git merge` itself" now limited to the orch-owned release worktree), step 1 (no fragment is `done`) and the skip of `release`. Its other decisions are unchanged.

## Implementation guidance

### `src/beads_orch/pipeline.py`

```python
def _release_back(ctx: StepContext, rel: dict, base: str, rb: str) -> Outcome | None:
    """Step 5 as Decision 1; returns a `wait` Outcome when the base moved again."""


def _merge_base_into_release(
    ctx: StepContext, rel: dict, base: str, directory: str, filename: str
) -> Outcome | None:
    """Decision 1 step 3: fast-forward B to main_merge, merge the base, guard, set rel["back"]."""
```

- `_release_steps` passes `directory` and `filename` (the changelog settings it already reads) to `_release_back`.
- `_release_state_ok(e, rel)`: the commit-id check covers `("commit", "main_merge", "back")`.
- `_release_version`: without `version_command` and without fragments it returns a `done` Outcome (`nothing to release: no changelog fragment in <dir>`) after setting `e["nothing_released"] = True`; the caller returns it unchanged.
- `_defaults()` gains `"nothing_released": False`; `_entry` loads `raw.get("nothing_released") is True`; `_begin` sets it to `False`.
- `_command(ctx)`: before `render`, when `ctx.entry["nothing_released"]` and the template's field names (`string.Formatter().parse`) include `version` or `tag`, log and return `done` with `<step> skipped: nothing released in this run`.
- `_restart_self(ctx)`: when `nothing_released` and not `installed`, log and return `done` with `restart-self skipped: nothing installed in this run`; no `RESTART`, no journal `restart` line.
- `_apply_one(db, r, e, now)`: for `skip` of `release`, the check of Decision 4 before advancing; on success set `e["version"]`, `e["tag"]` and log.

Error paths: a conflict aborts the merge (`git merge --abort`) and fails with the paths; a guard violation resets B by compare-and-swap and fails; a moved B fails with `_moved(...)`; `merge_into` `conflict` after `release.back` gives `wait`, other kinds fail; any `ValueError`, `RuntimeError` or `OSError` is caught by `_release` as today; a failed tag lookup in `_apply_one` keeps the values `null`.

### `src/beads_orch/gitops.py`

- `release_worktree(db, version, branch, commit, reuse)`: unchanged signature; the step-5 caller passes `reuse=(rel["main_merge"], rel.get("back"))` (non-`None` values only).
- The merge itself runs through `git("-c", "core.hooksPath=/dev/null", "merge", "--no-edit", f"refs/heads/{base}", cwd=path, check=False)` (argument list, no shell); conflict paths through the existing `unmerged_paths(path)`.

### Tests (offline; `tests/fakes/` unchanged)

- REQ-285: integration, `tests/integration/test_pipeline_release.py` (`test_req285_…` over "Ticket merged during the release", "Conflict in the merge back", "Base moves again before the merge", a planted `post-merge` hook that does not run, the diff-guard case, and a malformed `release.back`); `test_req153_h_moved_base_holds_and_skip_merges_nothing_twice` takes its hold from a conflicting change; `test_release_after_a_change` keeps `"merge" not in git_words(env)` ("Base did not move").
- REQ-286: integration, `tests/integration/test_pipeline_release.py` ("Gate-debt change"; the `no changelog fragment in` case of `test_version_failures` moves here) and `tests/integration/test_pipeline_command.py` (`{tag}`/`{version}` skipped, `{change}` runs, "Placeholder without a release step" unchanged); unit, `tests/unit/test_pipeline_restart.py` and `tests/unit/test_pipeline_state.py` (load default, non-bool, `_begin` reset).
- REQ-287: integration, `tests/integration/test_pipeline_release.py` ("Skip after the tag", "Skip before the tag", "Tag not on the release merge").

### Docs

`docs/extending.md` ("Change pipeline": the merge back, `nothing to release`, the skipped steps, the kept tag, the exception to `{tag} has no value in this run`), `docs/architecture.md` (the pipeline state entry fields), the CP9 row of `docs/security/threat-model.md` (security architect), `changelog.d/+release-step-holds.fixed.md`.

## Migration

- Workspaces: nothing to do. No `orch.toml` key; the behaviour applies from the next release step on.
- Existing `state.json` entries load unchanged (`release.back` absent, `nothing_released` `false`).
- Rollback: an older orch ignores both fields and holds at the merge back and on a release without fragments as before.
- This repo's Workflow follow-up (`openspec/changes/release-step-holds/tasks.md`):
  - after archive, close `beads-orch-gjf0` and `beads-orch-hbro` if `close-candidates` does not close them through the `Candidates:` line, with a reason naming the change;
  - no `orch.toml` change for this repo: the behaviour needs no key;
  - after the release and restart: the next change whose release overlaps a ticket merge into `develop` passes `release` without a hold, the log shows the merge back and `develop` contains `main` (`git merge-base --is-ancestor main develop`); the next gate-debt change (no fragment) logs `nothing to release`, `command:install skipped: nothing released in this run` and `restart-self skipped: nothing installed in this run`, and reaches `propose` without a hold ticket; count the release holds in the journal (`pipeline` lines with outcome `fail` at step `release`) for two weeks before and after, and file a candidate if the merge-back hold recurs.
