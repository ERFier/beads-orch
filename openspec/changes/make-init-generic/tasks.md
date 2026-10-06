# Tasks

## 1. Neutral multi-repo template and `--workspace`

- [ ] 1.1 Move the current `src/beads_orch/templates/orch.toml` to `templates/orch-workspace.toml`. Rewrite it so that:
  - the layout comment uses `my-system`, `my-app` and `my-lib`
  - `system_repo = "my-system"`
  - the repos are `[repos.my-system]`, `[repos.my-app]` and `[repos.my-lib]`, with neutral notes and a neutral `schemas_dir`
  - the comment `orch.py approve` is corrected to `orch approve`
  - the commented `[repos.beads-orch]` block is kept

  Verify: `tomllib` loads the file, and `grep -iE "csaf|kunbus|apt-inventory|package_finder"` on it finds nothing.
- [ ] 1.2 Add `--workspace` to the `init` sub-parser in `cli.py`. In that mode, `cmd_init` copies `orch-workspace.toml` verbatim. The success message names the mode. Verify with a test in a new `tests/test_init.py`: run `orch init --workspace` in `tmp_path` and check that the result loads with `Config().load()`.

## 2. Single-repo template and detection

- [ ] 2.1 Write the new single-repo template `templates/orch.toml`, based on this repo's hand-written `orch.toml`:
  - one repo, with `$repo`, `$base_branch` and `$test_command` placeholders
  - repo-level roles plus the `system-plan`, `system-arch`, `system-security-arch` and `answer-system` overrides, with a comment marking them temporary and naming the `single-repo-mode` change, which removes them
  - the tools block

  The template contains no other `$`. Verify by inspection, and with the test in 2.5.
- [ ] 2.2 Add a TOML basic-string quoting helper: escape `\` and `"`, and reject control characters. Verify with a unit test: a directory name containing `"` and `\` produces a file that `tomllib` parses, and `path` round-trips exactly.
- [ ] 2.3 Implement base-branch detection:
  - check `develop`, `main` and `master` as local refs, then the current branch
  - otherwise fall back to `main` with a warning
  - use `util.git(..., check=False)` with an argument list and no network access

  Verify with tests on temporary git repos: develop+main → `develop`, main only → `main`, only `trunk` → `trunk`, non-repo → `main` plus a warning.
- [ ] 2.4 Implement gate detection as an ordered rule table:
  1. `pyproject.toml` mentioning ruff
  2. `.pre-commit-config.yaml`
  3. `package.json`
  4. `go.mod`
  5. `pyproject.toml` without ruff
  6. otherwise empty, with a console hint

  Verify with a parametrised test in `tests/test_init.py`: one case per rule, plus pre-commit+package.json → pre-commit, plus no markers → empty with a hint.
- [ ] 2.5 Wire the default `orch init` to substitute the detected values with `string.Template.substitute`. Keep the `--force` check and the `.gitignore` handling. Print the detected repo, branch and gate, and mention `--workspace`. Verify with tests on the generated config:
  - it loads with `Config().load()`
  - it contains the repo roles listed in the workspace-init spec, every role has `level = "repo"`, and each `prompt` exists under the bundled `prompts/`
  - `--force` and `.gitignore` behave as before
- [ ] 2.6 Update the README "Set up a workspace" section: show `orch init` for a single repo, and `orch init --workspace` with placeholder repo names (`my-system`, `my-app`, `my-lib`) for multi-repo. Update the "Use" examples to `--repo my-app`. Update `docs/extending.md` §4 so it refers to the `--workspace` template's commented `[repos.beads-orch]` block, and mentions that `orch init` in the checkout gives a single-repo config. Verify by reading both files and with `grep -i csaf README.md docs/` returning nothing.

## 3. Neutral prompts and docstring

- [ ] 3.1 In `prompts/system-security-architect.md`, replace the example external entities with neutral ones: people, issue tracker, identity provider, LLM providers, package repositories, code hosting. Replace `"repo": "csaf-toolkit"` with `"repo": "my-app"`. Keep the first line unchanged. Verify: `git diff` shows line 1 untouched, and the end-to-end tests (`pytest tests/test_flow.py`) pass.
- [ ] 3.2 In the `src/beads_orch/specs.py` module docstring, change `csaf-system:openspec/changes/add-export` to `my-system:openspec/changes/add-export`. Verify that `ruff check .` passes.

## 4. Guard test, changelog, gate

- [ ] 4.1 Add the denylist guard test to `tests/test_init.py`:
  - `DENYLIST` contains at least `csaf`, `kunbus`, `apt-inventory`, `package_finder` and `keycloak`
  - it scans every file under the bundled `prompts/` and `templates/`, plus the output of both init modes
  - it matches case-insensitively and reports the file and the match on failure

  Verify that it passes now, and that it fails if `csaf` is temporarily added to a prompt.
- [ ] 4.2 Add the changelog fragment `changelog.d/+<ticket>.changed.md`. It says that `orch init` now writes a single-repo config derived from the current repo, that the multi-repo template moved to `orch init --workspace`, and that bundled templates and prompts no longer contain project-specific names. Verify with `towncrier build --draft --version 0.0.0`.
- [ ] 4.3 Run the full gate: `ruff check . && ruff format --check . && pytest`. All green.

## Workflow follow-up

- Out-of-scope follow-up: rename the test-fixture repos (`csaf-toolkit`, `csaf-pipeline`) in `tests/`. Record it with `orch backlog --from <id> ...` or as a `bd` ticket, not in this change.
- Archive the change after review and approval.
