# Proposal

## Why

The dispatcher assumes the system repo is a separate coordination repo. Whenever a ticket lives in `C.system`, it routes to the system roles: `system-plan`, `system-arch`, `system-security-arch` and `answer-system`. A repo that manages itself has no such repo. Today it only works if `orch.toml` redefines those four system roles at repo level with repo prompts. This repo's own `orch.toml` does exactly that, with a comment "remove once single-repo mode is built in". The single-repo template that `orch init` writes since `make-init-generic` (archived 2026-10-10) carries the same block, marked `TODO(single-repo-mode)` in `src/beads_orch/templates/orch.toml`. This change builds that mode in so the workaround can go.

## What Changes

- **Single-repo mode is recognised from the existing configuration.** If the repo named by `[workspace] system_repo` has `level = "repo"`, the workspace runs in single-repo mode. No new key is added. Existing multi-repo configs, whose system repo has `level = "system"`, behave exactly as before.
- **Routing follows the repo's level, not its identity.** In single-repo mode, every place that currently chooses a system role because "this is the system repo" chooses the repo role instead:
  - `orch plan` without `--repo` → `plan`
  - plans for security measures → `plan`
  - threats a security review marks as system-wide → `security-arch`, in the same repo
  - `orch ask --answerer opus|system` → `answer-opus`, with no mirror question
  - documentation tickets for general answers → `arch`
  - the "answered by" attribution → "architect"
  - delegation: a work package is rejected if its target repo has `level = "system"`, instead of "if it is the system repo". Valid multi-repo configs behave the same.
  - reference directories: `reference = "system"` adds the system repo's snapshot only if the system repo has `level = "system"`. In single-repo mode it adds nothing.
- **Config validation.** A system repo with `level = "repo"` is only valid when it is the only repo. Otherwise loading raises `ConfigError`, like the gate keys do, so `orch` exits 2 with a clear message before any `bd` write or dispatch, and a running dispatcher that reloads such a config logs `config reload failed` and keeps the previous one. Before, such a config silently stranded system tickets, because no role matched their level.
- **The system role definitions become optional in single-repo mode.** A config without `system-plan`, `system-arch`, `system-security-arch`, `answer-system`, `system-spec-archive` and `delegate` works. Existing overrides that redefine them at repo level stay harmless: they are simply never routed to, except for tickets that already carry those labels.
- **This repo's `orch.toml`** has its override block removed, but not by this change's tickets. The file is tracked, and the running dispatcher rereads it from the main checkout: a dispatcher older than this change still needs the overrides. The block is removed on a `chore/` branch after the release that contains this change is installed.
- **`orch init` writes a single-repo config by default, with no system-role overrides.** The single-repo template loses its override block and its `TODO(single-repo-mode)` comment.
- **Docs:** `docs/architecture.md` describes single-repo mode. The README already describes a single-repo setup (`orch init` without `--workspace`) and needs no change.

## Capabilities

### New Capabilities

- `ticket-routing`: how the dispatcher picks a role for planning, answers, security follow-ups and decision documentation, depending on the workspace mode (multi-repo with a system repo, or single-repo).
- `workspace-config`: validation rules for the `[workspace]` and `[repos]` structure that decide the workspace mode, and which roles a config must define in each mode.

### Modified Capabilities

- `workspace-init`: the generated single-repo configuration defines no system roles and loads in single-repo mode (requirement "Generated single-repo configuration is complete").

## Impact

- Code:
  - `src/beads_orch/config.py`: mode detection and validation at load.
  - `cli.py`: `cmd_plan` and `cmd_ask`.
  - `kinds.py`: `_plan_mitigations`, `_file_new_threats`, the answer attribution and `process_delegate`.
  - `state.py`: `add_pending_decision`.
  - `gitops.py`: `reference_dirs`.
  - `templates/orch.toml`: the override block is removed.
- Unchanged:
  - `loop.py`, which already matches roles by level.
  - `specs.py`, which already routes spec archiving by level.
  - Prompts: in single-repo mode the `$SYSTEM_REPO` and `$SYS_*` placeholders resolve to the repo itself, which is correct.
- Tests:
  - a single-repo variant of the `workspace` fixture in `tests/conftest.py`
  - a new `tests/test_single_repo.py`, including an end-to-end test of a one-repo workspace from `orch plan --change` to the archive. It imports the OpenSpec helpers from `tests/test_openspec.py`, as `tests/test_flow.py` already does. Tests that start orch carry the `e2e` marker.
  - `tests/test_init.py`: the generated config contains no system roles
  - the existing multi-repo tests must stay green unchanged
- Compatibility: `orch.toml` gets no new keys and no key changes meaning. The result-file fields are untouched. The new validation error affects only configs that could not work before. One `added` changelog fragment and one `changed` fragment for the validation.
- Out of scope: neutralising `$SYS_*` text in repo prompts, for example "system ADRs" wording that reads oddly in single-repo mode.
