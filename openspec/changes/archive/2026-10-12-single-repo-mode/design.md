# Design

## Context

The uses of `C.system` in the code serve two different purposes:

- **Level decisions:** "is this the system level?"
  - `cli.cmd_plan`
  - `cli.cmd_ask` (label and answerer)
  - `kinds._plan_mitigations`
  - `kinds._file_new_threats`
  - the answer attribution in `kinds`
  - the target check in `kinds.process_delegate`
  - `state.add_pending_decision`
  - `gitops.reference_dirs`
- **Identity:** "which repo coordinates?"
  - `all_dbs` order
  - `state._dbs_for`
  - the "System decisions" heading in `state.decisions_text`
  - the question-mirror target
  - the `$SYSTEM_*` prompt placeholders
  - `loop.sync_work_packages`
  - the default repo of `cmd_plan` (`a.repo or C.system`) and of `spec-constitution`

Only the level decisions change. The identity uses already behave correctly when the system repo is the only repo: `_dbs_for` returns `[db]`, the mirror is never created, and no `delegate` tickets exist because only the system planner creates them.

`loop.next_ticket` already matches roles by `level_of(db)`, and `specs.py` already chooses `system-spec-archive` by level. See proposal.md for the motivation.

## Goals / Non-Goals

**Goals:**
- Make every role choice depend on the repo's level, through one helper.
- Reject a mixed config early, instead of failing silently at runtime.
- Leave multi-repo behaviour byte-for-byte unchanged, proven by the existing tests passing without edits.

**Non-Goals:**
- Changing identity uses of `C.system`.
- Rewording prompts.
- Adding a new `orch.toml` key such as `mode = "single"`.
- Detection logic of `orch init` (repo name, branch, gate). That belongs to `make-init-generic`. This change only removes the override block from its template (Decision 7).

## Decisions

1. **Detect the mode from `level` instead of adding a key.**
   - A single repo set to `level = "repo"` is how users already write such configs, including this repo's own. Those configs switch to the built-in mode automatically, with no migration.
   - Alternatives considered:
     - An explicit `[workspace] mode` key. This adds a second source of truth that can contradict `level`.
     - "Exactly one repo in `[repos]`". This would change the behaviour of a one-repo workspace whose repo is `level = "system"`. That is odd, but it is valid today.

2. **One helper, `is_system_level(db)` in `config.py`** (equivalent to `level_of(db) == "system"`). It replaces the comparisons with `C.system` at the eight level-decision sites only. A short comment in `config.py` names the distinction between level decisions and identity, so future code picks the right check. Two sites need more than a swap:
   - `process_delegate` rejects a target if `is_system_level(target)`. In a valid multi-repo config that is exactly the system repo, so behaviour is unchanged.
   - `reference_dirs` refreshes the system snapshot for `reference = "system"` only if `is_system_level(C.system)` and `db != C.system`. In single-repo mode it returns `[]` as before, but now because there is no system level, not by the accident of identity.

3. **Validation in `Config.load`.** After `self.system` is set, if the system repo's level is `"repo"` and `len(self.repos) > 1`, it raises `ConfigError` with this message: `orch.toml: system_repo '<x>' has level "repo": that is single-repo mode and allows only one repo. Set level = "system" for '<x>' or remove the other repos.`
   - `ConfigError` is how `Config.load` already rejects wrong gate keys (REQ-32): `cli.main` turns it into exit 2 before any `bd` write or dispatch, and `reload_if_changed` logs `config reload failed: …` and keeps the previous configuration. No new error path is needed.
   - The level is read from the loaded `[repos]` table (`level` defaults to `"repo"`), since `level_of` reads the global `C`, which is not yet updated during `load`.
   - A missing `system_repo` key in `[repos]` is out of scope. It already raises a `KeyError` today.

4. **`cmd_ask` in single-repo mode:**
   - `--answerer system` collapses to `opus`. The existing line already does this when `db == C.system`, and in single-repo mode every ticket's `db` is `C.system`.
   - The label becomes `role:answer-opus`, because `is_system_level(db)` is false.
   - No mirror is created, because the answerer is no longer `system`.

   So the change in `cli.py` is to swap the label condition. The collapse condition stays.

5. **Test fixture.** The `workspace` fixture in `tests/conftest.py` is a factory, `make(plugin_files=(), extra_roles="")`. It gets a parameter `single=False`. `make(single=True)`:
   - creates one repo `app` with base branch `develop`
   - writes `orch.toml` into it with `system_repo = "app"`, `level = "repo"`, and only the repo-level entries of `ROLES`
   - returns a `Workspace` whose `sys` is that repo, so `ws.orch(...)` runs there. `Workspace.__init__` gets an optional system-repo path, defaulting to today's `root / "sys"`.

   The multi-repo default path is untouched.

6. **Legacy overrides.** No special code. A ticket labeled `role:system-plan` still dispatches if the config defines `system-plan` at `level = "repo"`, because `next_ticket` checks level equality only. One test pins this.

7. **The init template after `make-init-generic`.**
   - `make-init-generic` has landed (archived 2026-10-10). Its single-repo template, `src/beads_orch/templates/orch.toml`, ends with a "single-repo overrides" block (`system-plan`, `system-arch`, `system-security-arch`, `answer-system` at `level = "repo"`) and the comment `TODO(single-repo-mode)`.
   - This change deletes that block and its comment. `tests/test_init.py::test_single_repo_roles_all_repo_level` already checks the repo roles; it gets an assertion that no `system-*`, `answer-system` or `delegate` role is written and that the config loads in single-repo mode.
   - This is a MODIFIED requirement of the living `workspace-init` spec ("Generated single-repo configuration is complete").

## Risks / Trade-offs

- [A role-choice site is missed and still routes to a system role] → The full-flow test in single-repo mode runs with no system roles defined. A stray `role:system-*` ticket would never be picked up, and the test asserts that no ticket is left with an unmatched role label.
- [Prompts mention "system ADRs" and the "contract registry" in `$SYSTEM_REPO`, which now point to the repo itself] → This is harmless, because the paths are the repo's own. Rewording is out of scope (see proposal).
- [In single-repo mode the decisions text heading reads "System decisions" for the repo's own decisions file] → Only the label is affected, so it is cosmetic. Rewording it belongs with the prompt rewording, which is out of scope.
- [The new validation error breaks a config that "worked"] → Such a config left system tickets unrouted. The `changed` fragment says so, and the error message gives the fix.

## Migration Plan

1. Existing multi-repo workspaces need nothing.
2. Single-repo workspaces with the override block keep working. They can delete the block at their own pace.
3. For this repo, the override block stays in the tracked `orch.toml` until the release that contains this change is installed: the running dispatcher rereads `orch.toml` from the main checkout, and an older dispatcher still needs the overrides. After the install, the block and the header comment that explains it are removed on a `chore/` branch. This is a workflow follow-up, not a task of this change.
