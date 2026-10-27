# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADR (task 1.1) assigns the requirement numbers (`REQ-<n>`) to the three ADDED requirements: the next free numbers after the highest one in `docs/` (REQ-284 at the time of writing, unless a change merged in between takes it), in spec order:
- `n`: change-pipeline "The merge back follows a moved base";
- `n+1`: change-pipeline "A change without fragments releases nothing";
- `n+2`: change-pipeline "A skipped release keeps its tag".

There is no new e2e test: every behaviour is one pipeline step over temporary git repos with the fake gate and the fake `bd` (integration), or a state transition of `_apply_one`, `_entry` and `restart-self` (unit). `tests/fakes/` does not change. Two existing tests change because the behaviour changes on purpose (named in tasks 2.1 and 3.1); no other existing test is weakened.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0050-release-step-holds.md` (the next free number).
  - Content: design Decisions 1–5, their rejected alternatives, the invariants, the risks and the requirement numbers. It amends ADR-0026 Decision 6 (step 5: the merge of a moved base into the release branch, the sentence "orch never runs `git merge` itself" now limited to the orch-owned release worktree; step 1: no fragment is `done`; the skip of `release`) and builds on ADR-0019 (`merge_into`, `ensure_base`).
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style, and mark ADR-0026 as amended by ADR-0050 in its status line.
  - Add the three requirement ids to the "Requirement index" of `docs/security/threat-model.md`, class `spec`, capability `change-pipeline`. Add one sentence to the mitigation of the change-pipeline row CP9: the merge back merges a moved base only in the orch-owned release worktree with hooks off, and a diff guard allows only changelog output into the base.
  - Files: `docs/adr/0050-release-step-holds.md`, `docs/decisions.md`, `docs/adr/0026-change-pipeline.md` (status line), `docs/security/threat-model.md`.
  - Verify: the ADR names the candidates `beads-orch-gjf0` and `beads-orch-hbro`, the state fields `release.back` and `nothing_released`, and says the change is not BREAKING for `orch.toml`, `state.json`, result files or the journal. The doc checks and the requirement-index guard (unit) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Merge back after a moved base

- [ ] 2.1 In `pipeline.py` and `gitops.py` (design Decision 1 and Decision 5's `release.back`):
  - `_release_back` follows steps 1–4 of Decision 1; `_release_state_ok` accepts `back` as a commit id like `commit` and `main_merge`;
  - `gitops.release_worktree` also reuses the release branch when its tip is `release.main_merge` or `release.back` (the caller passes them in `reuse`);
  - the merge runs `git -c core.hooksPath=/dev/null merge --no-edit refs/heads/<base>` in the release worktree; a conflict is aborted and its paths (`gitops.unmerged_paths`, at most five, cleaned) go into the hold message;
  - the diff guard reuses `_diff_violation`.
  - Files: `src/beads_orch/pipeline.py`, `src/beads_orch/gitops.py`, `tests/integration/test_pipeline_release.py`.
  - Verify (integration, `tests/integration/test_pipeline_release.py`, temporary repos, fake gate, `env.moves` spy on `_move_branch`): `test_req<n>_…` parametrized over "Ticket merged during the release" (`moved_develop` during the release: done, `develop` contains `main` and `other.txt`, `env.moves` ends with `develop`, `git diff <moved develop> develop` lists only the changelog and the deleted fragments), "Conflict in the merge back" (the moved commit changes the released fragment: held, the message names the fragment path, `main` and the tag unchanged, `develop` unmoved), "Base moves again before the merge" (a second commit on `develop` by patching `merge_into` once to move it first: the first pass waits, the next pass is done), and a planted `post-merge` hook in the repo that does not run. `test_req153_h_moved_base_holds_and_skip_merges_nothing_twice` keeps its skip part but takes its hold from the conflicting change (its old clean case is the first new case); `test_release_after_a_change` keeps `"merge" not in git_words(env)` ("Base did not move"). A diff-guard case: the merge back of a base whose merge result would change a file outside the changelog holds with `merge back changes <path> outside the changelog` (patch `_diff_violation` for the back merge only). A malformed `release.back` in the entry holds with `state entry malformed: release` next to `test_req153_d_stored_branch_must_match`.
  - TEST: `python -m pytest -q tests/integration/test_pipeline_release.py`

## 3. Release without fragments

- [ ] 3.1 In `pipeline.py` (design Decisions 2, 3 and 5's `nothing_released`):
  - `_defaults`, `_entry` (`raw.get("nothing_released") is True`) and `_begin` (reset to `false`) know `nothing_released`;
  - without `version_command`, no fragment makes `_release_steps` return `done` with `nothing to release: no changelog fragment in <dir>` and set `nothing_released`, leaving `release`, `version` and `tag` `null`;
  - `_command`: with `nothing_released`, a template naming `{version}` or `{tag}` (by `string.Formatter().parse`) is `done` with `<step> skipped: nothing released in this run` and the same log line, without running;
  - `_restart_self`: with `nothing_released` and `installed` false, `done` with `restart-self skipped: nothing installed in this run`, without a restart.
  - Files: `src/beads_orch/pipeline.py`, `tests/integration/test_pipeline_release.py`, `tests/integration/test_pipeline_command.py`, `tests/unit/test_pipeline_state.py`, `tests/unit/test_pipeline_restart.py`.
  - Verify: integration `tests/integration/test_pipeline_release.py`: `test_req<n+1>_…` "Gate-debt change" for the release step (done, message, no gate line, no new branch, tag or move); the `no changelog fragment in` case of `test_version_failures` moves into this test, the two other cases stay holds; a `version_command` run without fragments behaves as before. Integration `tests/integration/test_pipeline_command.py`: `test_req<n+1>_…` parametrized over `{tag}` and `{version}` commands (done, not run: no command log, the skip log line), "Command without release values" (`{change}` runs) and "Placeholder without a release step" (the existing `{tag} has no value in this run` case passes unchanged). Unit `tests/unit/test_pipeline_restart.py`: "restart-self skipped" (no `RESTART`, no journal `restart` line, `index` advanced) and, with `installed` true, the restart as before. Unit `tests/unit/test_pipeline_state.py`: an entry without `nothing_released` loads as `false`, a non-bool value as `false`, and `_begin` resets it.
  - TEST: `python -m pytest -q tests/integration/test_pipeline_release.py tests/integration/test_pipeline_command.py tests/unit/test_pipeline_state.py tests/unit/test_pipeline_restart.py`

## 4. Skip keeps the tag

- [ ] 4.1 In `pipeline._apply_one` (design Decision 4): a `skip` of `release` sets `entry.version` and `entry.tag` from `entry.release` when `_release_state_ok` holds, the record has `tag` and `main_merge`, and `refs/tags/<tag>^{commit}` equals `release.main_merge`; it logs `pipeline <db>: release skipped; keeping <tag> for later steps`. Otherwise unchanged.
  - Files: `src/beads_orch/pipeline.py`, `tests/integration/test_pipeline_release.py`.
  - Verify (integration, `tests/integration/test_pipeline_release.py`, temporary repos): `test_req<n+2>_…` parametrized over "Skip after the tag" (a held run after step 4, skipped: `entry.tag` `v0.17.0`, and a following `command:install` with `echo {tag}` runs at `release.main_merge` and prints `v0.17.0`), "Skip before the tag" (held at step 3: values stay `null`, the command holds with `{tag} has no value in this run`) and "Tag not on the release merge" (the tag moved by the test to another commit before the skip: no value, the tag unchanged). `test_req160_c_bad_requests_are_removed_logged_and_change_nothing` and the other skip tests in `tests/unit/test_pipeline_state.py` pass unchanged.
  - TEST: `python -m pytest -q tests/integration/test_pipeline_release.py tests/unit/test_pipeline_state.py`

## 5. Docs

- [ ] 5.1 Update the docs and write the user-facing fragment:
  - `docs/extending.md`, "Change pipeline": the release's merge back of a moved base and its conflict message; no fragment gives `nothing to release`; the skipped `command:` and `restart-self` steps in such a run; a skip of `release` keeps an existing tag; the placeholder rule `{tag} has no value in this run` names the exception;
  - `docs/architecture.md`: the pipeline state entry fields `nothing_released` and `release.back`;
  - `changelog.d/+release-step-holds.fixed.md`: a ticket merged into the base during a release no longer holds the pipeline at the merge back unless it conflicts; a change without changelog fragments passes `release`, `command:` steps that use `{version}` or `{tag}` and `restart-self` without a hold; `orch pipeline skip release` keeps a tag the release already created.
  - Files: `docs/extending.md`, `docs/architecture.md`, `changelog.d/+release-step-holds.fixed.md`.
  - Verify (unit): the doc and extending tests pass; `towncrier build --draft --version 0.0.0` lists the fragment.
  - TEST: `python -m pytest -q tests/unit/test_extending.py && towncrier build --draft --version 0.0.0`

## 6. Integration

- [ ] 6.1 Run the merge gate command and `openspec validate release-step-holds --strict` on the integration branch.
  - Verify: both pass.

## Workflow follow-up

- After archive, close `beads-orch-gjf0` and `beads-orch-hbro` if `close-candidates` does not close them through the `Candidates:` line, with a reason naming the change.
- No `orch.toml` change for this repo: the behaviour needs no key.
- After the release and restart:
  - the next change whose release overlaps a ticket merge into `develop` passes `release` without a hold; the log shows the merge back and `develop` contains `main` (`git merge-base --is-ancestor main develop`);
  - the next gate-debt change (no fragment) logs `nothing to release`, `command:install skipped: nothing released in this run` and `restart-self skipped: nothing installed in this run`, and reaches `propose` without a hold ticket;
  - count the release holds in the journal (`pipeline` lines with outcome `fail` at step `release`) for two weeks before and after, to check that the merge-back hold no longer recurs; if it does, file a candidate.
