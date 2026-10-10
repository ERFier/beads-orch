# Proposal

## Why

`orch init` writes a template that is really the configuration of one particular workspace: the layout comment, the `csaf-*` repos, `apt-inventory`, and notes such as "KUNBUS company layer: Jira adapter". Anyone else has to delete most of it before `orch` can run, and the package leaks names that have nothing to do with the dispatcher. A few prompts, the `specs.py` docstring and the README use the same names in their examples.

The most common first use is a single repo that manages itself, which the template doesn't support at all today. This repo's own `orch.toml` had to be written by hand, with role overrides, to make that work.

## What Changes

- **`orch init` (default) writes a single-repo configuration for the current repo.** It derives the following from the working directory:
  - repo name: the directory name
  - base branch: `develop` if it exists, else `main`, else `master`, else the current branch
  - gate (`test_command`): from marker files
    - `pyproject.toml` that mentions ruff → `ruff check . && ruff format --check . && pytest`
    - `.pre-commit-config.yaml` → `pre-commit run --all-files`
    - `package.json` → `npm test`
    - `go.mod` → `go test ./...`
    - `pyproject.toml` without ruff → `pytest`
    - no match → empty, with a comment telling the user to fill it in

  The repo is its own system repo. The system roles are defined at repo level, the same way this repo's hand-written `orch.toml` does it today. This is a temporary workaround; the `single-repo-mode` change removes it.
- **New flag `orch init --workspace`** writes the multi-repo template with neutral placeholder names (`my-system`, `my-app`, `my-lib`) and neutral notes. Nothing is detected in this mode.
- **`orch init` changes its default.** Before, it wrote the multi-repo template. Now that template needs `--workspace`. Only the content written by `init` changes: `orch.toml` keys and result-file fields stay as they are, so existing workspaces are not affected. A `changed` fragment describes the new behaviour.
- **Neutral examples in shipped content:**
  - `system-security-architect.md`: the external entities and the `SREQ` example repo no longer name real products or repos.
  - `specs.py` module docstring: the cross-repo `Spec:` example no longer names a real repo.
  - README: the "Set up a workspace" and "Use" sections no longer name real repos.
  - `docs/extending.md`: the sentence about the commented `[repos.beads-orch]` block is updated to match the new templates.
- **Guard tests:**
  - One test fails if any bundled template, any bundled prompt, or the output of `orch init` / `orch init --workspace` contains a project-specific name.
  - Tests cover base-branch and gate detection.

## Capabilities

### New Capabilities

- `workspace-init`: what `orch init` writes. This covers single-repo detection of name, base branch and gate, the `--workspace` multi-repo template, the overwrite and `.gitignore` handling, and the rule that the generated configuration loads, defines the repo-level roles and defines no system-level role.
- `bundled-content`: what the package ships besides code (role prompts and config templates), and the rule that it contains no project-specific names.

### Modified Capabilities

None. There are no existing specs under `openspec/specs/`.

## Impact

- Code:
  - `src/beads_orch/cli.py`: `cmd_init` and the `init` sub-parser get the `--workspace` flag.
  - Detection lives in a small helper next to `cmd_init`.
- Templates:
  - `src/beads_orch/templates/orch.toml` is replaced by a single-repo template.
  - New `src/beads_orch/templates/orch-workspace.toml` holds the multi-repo template.
- Prompts: `src/beads_orch/prompts/system-security-architect.md`. Its first line stays the same, because the fake agent recognises roles by it.
- Docs: `README.md`, `docs/extending.md`, `src/beads_orch/specs.py` (docstring only).
- Tests: a new `tests/test_init.py`.
- Changelog: a `changed` fragment.
- Out of scope:
  - The test fixtures in `tests/` (repo names `csaf-toolkit` and `csaf-pipeline` in `conftest.py` and the flow tests). They don't ship with the package. Renaming them is a separate backlog item.
  - Built-in single-repo mode in the dispatcher. The generated config works around it with role overrides, as the existing hand-written config does. The `single-repo-mode` change builds the mode in and then removes the overrides from the template.
- Compatibility: no new dependencies. The format of `orch.toml` and of the result file is unchanged, so no ADR is needed.
