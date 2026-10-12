# Tasks

## 1. Test fixture for single-repo workspaces

- [ ] 1.1 Extend the factory returned by the `workspace` fixture in `tests/conftest.py`, today `make(plugin_files=(), extra_roles="")`, with a parameter `single=False`. With `single=True` it:
  - creates one repo `app` (base branch `develop`) holding `orch.toml`, with `system_repo = "app"` and `level = "repo"`
  - writes only the repo-level roles from `ROLES`, plus `extra_roles`
  - returns a `Workspace` whose `sys` is `app`; `Workspace.__init__` gets an optional system-repo path that defaults to `root / "sys"`

  Verify: the existing tests pass unchanged, and a smoke test `ws = workspace(single=True); ws.orch("status")` succeeds.

## 2. Mode detection and validation

- [ ] 2.1 Add `is_system_level(db)` to `config.py`, with a short comment that separates role choice from system-repo identity.
- [ ] 2.2 Add the mixed-config validation to `Config.load` as a `ConfigError`, using the error text from design.md Decision 3. Verify in `tests/test_single_repo.py`:
  - take a `workspace(single=True)`, append a `[repos.b]` block (`path = "b"`, `level = "repo"`) to its `orch.toml`, and check that `orch status` exits 2, the output names `app` and the fix, and the fake `bd` call log has no write. A second git repo is not needed, because loading fails first.
  - in-process: load a valid single-repo config into a `Config`, rewrite the file with the `[repos.b]` block, call `reload_if_changed()`, and check that the log contains `config reload failed` and `C.repos` still has only `app`.

## 3. Routing by level

- [ ] 3.1 `cli.cmd_plan`: choose the role with `is_system_level(db)`. Verify that `orch plan "X"` in a single-repo workspace creates a ticket labeled `role:plan`, and that the multi-repo test in `test_flow.py` still gets `role:system-plan`.
- [ ] 3.2 `cli.cmd_ask` (also reached through `orch-agent ask`): choose the label with `is_system_level(db)`, and keep the answerer collapse. Verify that `orch ask --answerer system` in a single-repo workspace creates one `role:answer-opus` question and the stored question has no `mirror`.
- [ ] 3.3 In `kinds.py`, use `is_system_level` in three places:
  - the plan role in `_plan_mitigations`
  - the target and role in `_file_new_threats`: in single-repo mode a system-wide threat goes to `db` with `security-arch`
  - the answer attribution

  Verify with fake-agent tests in a single-repo workspace: mitigations give `role:plan`, a `"system": true` threat gives `role:security-arch` in `app`, and a general answer is recorded as "architect".
- [ ] 3.4 `state.add_pending_decision`: choose the role with `is_system_level(target)`. Verify that a general answer in single-repo mode creates a "Document decision" ticket labeled `role:arch`.
- [ ] 3.5 Make two more sites level-based (see design Decision 2):
  - `kinds.process_delegate`: reject the target if `is_system_level(target)`
  - `gitops.reference_dirs`: refresh the system snapshot only if `is_system_level(C.system)` and `db != C.system`

  Verify:
  - the existing multi-repo delegate tests pass unchanged
  - a delegate ticket with `repo:sys` gets `needs-human`
  - in single-repo mode, a role with `reference = "system"` leaves no `.orch-snapshot/app` behind

## 4. End-to-end and compatibility

- [ ] 4.1 Add the acceptance test: an OpenSpec change in single-repo mode, from plan to archive, with no system roles defined. Mark it `@pytest.mark.e2e`.
  - Import `add_change` and `git` from `tests.test_openspec`, as `tests/test_flow.py` already does; `add_change` takes the repo as its second argument. Do not move or change the helpers.
  - In a `workspace(single=True)`, call `add_change(ws, "app")`, run `orch plan --change add-json-export` (no `--repo`), then `ws.cycle()` until nothing is ready.

  Assert:
  - the plan ticket is labeled `role:plan`
  - every spec task is merged into `develop`
  - the archive ticket is labeled `role:spec-archive` and closed
  - `develop:openspec/specs/export/spec.md` contains "JSON export"
  - no ticket carries a `role:` label that is missing from the config
- [ ] 4.2 Add a legacy-override test: a single-repo config that also defines `system-plan` at `level = "repo"`. A ticket created by hand with `role:system-plan` is dispatched by `orch run --once`. Mark it `@pytest.mark.e2e`.
- [ ] 4.3 Docs: add a short "Single-repo mode" paragraph to `docs/architecture.md`, next to the routing description ("One loop iteration"): how the mode is detected, the role mapping, and the validation rule. Say that the flow diagram's `system-plan` and the system roles apply in multi-repo mode only. The README already describes the single-repo setup and stays unchanged.

  Verify by reading it, and check that `docs/extending.md` still describes the `$SYSTEM_*` placeholders and section 4 ("Changing orch itself — with orch") correctly.
- [ ] 4.4 Add changelog fragments:
  - `changelog.d/+<ticket>.added.md`: built-in single-repo mode; the system-role overrides are no longer needed.
  - `changelog.d/+<ticket>.changed.md`: a system repo with `level = "repo"` next to other repos is now rejected at load.

  Verify with `towncrier build --draft --version 0.0.0`.
- [ ] 4.5 The init template (design Decision 7, `workspace-init` delta):
  - remove the "single-repo overrides" block and its `TODO(single-repo-mode)` comment from `src/beads_orch/templates/orch.toml`
  - in `tests/test_init.py::test_single_repo_roles_all_repo_level`, add assertions that the output defines no `system-plan`, `system-arch`, `system-security-arch`, `system-spec-archive`, `answer-system` or `delegate` role, and that it loads in single-repo mode

  Verify that `pytest tests/test_init.py` passes.
- [ ] 4.6 Run the full gate: `ruff check . && ruff format --check . && pytest`. All green.

## Workflow follow-up

- After installing a release with this change, remove the "single-repo overrides" block and the header comment that explains it from this repo's tracked `orch.toml`, on a `chore/` branch. Not earlier: the running dispatcher rereads `orch.toml` from the main checkout, and an older dispatcher still needs the overrides.
- Archive the change after review and approval.
