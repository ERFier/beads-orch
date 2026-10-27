# Proposal

## Why

- **A ticket merged into the base during the release holds the pipeline at the merge back.** Seen on 2026-10-27 with orch 0.34.0, after change `needs-human-triage`:
  - the change merged into `develop` at 09:56 (`0f81596`), and the pipeline run took that commit as `entry.commit`;
  - the docs ticket `beads-orch-ywpx` merged into `develop` at 10:28 (`d0b9d0e`);
  - the `release` step built `Release 0.34.0` on `chore/release-0.34.0` from `entry.commit`, merged it into `main` and created tag `v0.34.0` at 10:52;
  - step 5 (`pipeline._release_back`) calls `gitops.merge_into(main, develop)`, whose precondition is that `develop` is an ancestor of `main`. It was not, so `merge_into` returned kind `conflict`, and the pipeline held at `release` with `develop moved since the release; merge main into develop by hand, then orch pipeline skip release` (hold ticket `beads-orch-72fq`).

  There was no real conflict: `git merge-tree develop main` was clean (`CHANGELOG.md` and the removed fragments). The supervisor merged `main` into `develop` by hand (`ed49f8e`) and skipped the step. Any ticket merged into the base after the change merge (not only during the release step) causes this hold, because the release builds on `entry.commit`. With `max_parallel > 1` (ADR-0046) ticket merges between a change merge and its release are expected; how often this hold would recur is not measured here.
- **A change without a changelog fragment holds the pipeline twice.** Seen on 2026-10-26 with orch 0.29.0: change `change-ticket-tree-test-debt` (tests only, a gate-debt change) merged into `develop` at `ac5941b`.
  - `release` held with `no changelog fragment in changelog.d; nothing to release` (hold ticket `beads-orch-c2ov`);
  - after `orch pipeline skip release`, `command:install` held with `{tag} has no value in this run`, and the supervisor skipped it too.

  A gate-debt change has no user-visible change and so no fragment, so this happens after every such change.
- **A skipped release drops a tag it already made.** On 2026-10-27, after the hold above, `orch pipeline skip release` advanced the run without setting `entry.version` and `entry.tag`, although `v0.34.0` existed on the release merge. `command:install` then held with `{tag} has no value in this run` and would have left orch on 0.33.0. The supervisor ran the configured `pipx` install by hand and skipped `command:install`.

This change takes the candidates `beads-orch-gjf0` and `beads-orch-hbro`.

Candidates: beads-orch-gjf0, beads-orch-hbro

## What Changes

- **The merge back follows a moved base.** When the base branch moved since the release started, step 5 first merges the base into orch's own release branch in the orch-owned release worktree, after fast-forwarding that branch to the release merge. It then merges the release branch into the base with `merge_into`, as for a ticket after `ensure_base`. Before that, it checks that the merge changes the base only in the changelog file and the fragment directory. A real conflict still holds, now naming the conflicting paths. Without a moved base nothing changes.
- **A change without fragments releases nothing and does not hold.** Without `version_command`, a `release` step that finds no changelog fragment is `done` with `nothing to release: no changelog fragment in <dir>` and records that the run released nothing. In such a run:
  - a `command:<name>` step whose command uses `{version}` or `{tag}` is `done` without running, with a log line;
  - `restart-self` is `done` without a restart when no step changed orch's installation.

  The run then goes on with the next steps (for example `propose`).
- **A skipped release keeps a tag it made.** `orch pipeline skip release` sets `{version}` and `{tag}` for the later steps when the run's release record names a tag that exists and points at the recorded release merge. Otherwise the skip works as today.

New state fields: `release.back` (the merge of the base into the release branch, a commit id) and `nothing_released` (bool) in a repo's pipeline entry in `state.json`; entries without them load as before (`null`, `false`). Changed outputs: the hold message of a conflicting merge back (names the paths), the `release` done message without fragments, and new log lines for the skipped command and restart steps and for a skip that keeps a tag. No new `orch.toml` key, result-file field, journal field, hook event, kind, label, CLI command, module or dependency. Not BREAKING for `orch.toml`, `state.json`, result files or the journal.

Out of scope:
- Holding ticket merges into the base while a release runs (a scheduler key for the base branch). Design Decision 1 rejects it.
- A release that takes the base tip at the release step instead of `entry.commit`. It would release tickets that were not part of the change.
- Changing the release with `version_command` when there is no fragment: `version_command` decides the version, so the step behaves as today.
- Skipping other kinds of steps (plugin kinds, `human:`) in a run without a release.
- Pushing anything, or moving the release branch other than by `merge_into` from the release commit (ADR-0026 is unchanged here).

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `change-pipeline`: the merge back follows a moved base; a release without fragments releases nothing and the steps that need its values are skipped; a skipped release keeps an existing tag.

## Impact

- **Code:** `pipeline.py` (`_release_back` with the base merge, `_release_version` and `_release_steps` for the empty release, `_release_state_ok` for `release.back`, `_defaults`, `_entry` and `_begin` for `nothing_released`, `_command` and `_restart_self` for the skips, `_apply_one` for the skip of `release`), `gitops.py` (`release_worktree` reuse of the release merge and `release.back`; a merge of the base into the release worktree with hooks off).
- **Tests:** offline, temporary git repos, the fake gate and the fake `bd`. Integration tests in `tests/integration/test_pipeline_release.py` and `tests/integration/test_pipeline_command.py`; unit tests in `tests/unit/test_pipeline_state.py` and `tests/unit/test_pipeline_restart.py`. The test of the moved base (`test_req153_h_…`) moves its hold case to a real conflict; the `no changelog fragment` case of `test_version_failures` becomes the new "nothing to release" test. `tests/fakes/` unchanged. No new e2e test.
- **Docs:** ADR-0050 (next free number) and its line in `docs/decisions.md`, ADR-0026 marked as amended (Decision 6, step 5, and "orch never runs `git merge` itself" for the release worktree), the requirement index and the change-pipeline rows (CP9) in `docs/security/threat-model.md`, `docs/extending.md` (the release, placeholders, `restart-self`), `docs/architecture.md` (the pipeline state entry), and one `fixed` fragment.
- **Invariants:** no push and no tag moved, unchanged. The base still moves only by the merge commit of `merge_into` (compare-and-swap). The new `git merge` runs only in the orch-owned release worktree on orch's own release branch, which AGENTS.md allows ("never runs `git merge` in a checkout it does not own"). The merge back still brings only the release commit into the base, now checked by a diff guard. Hooks never stopping the loop is not touched.
