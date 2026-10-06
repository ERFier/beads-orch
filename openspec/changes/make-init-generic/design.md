# Design

## Context

- `cmd_init` in `src/beads_orch/cli.py` copies `templates/orch.toml` byte-for-byte and appends `.orchestra/` to `.gitignore`. The package has no templating for config, only `string.Template` for prompts.
- The dispatcher still assumes a separate system repo. It routes to the system role names (`system-plan`, `system-arch`, `system-security-arch`, `answer-system`) whenever a ticket lives in `C.system`. This repo's hand-written `orch.toml` works around that by defining those roles at `level = "repo"` with repo prompts. The loop only picks a role whose level matches `level_of(db)`.
- `specs.py:268` picks `system-spec-archive` only when the repo's `level` is `system`. A single repo with `level = "repo"` gets `spec-archive`, so that role needs no override.
- Prompts are read by the fake agent through their first line. The edit to `system-security-architect.md` touches lines 9 and 25 only.

## Goals / Non-Goals

**Goals:**
- A generated single-repo config that the dispatcher can run unchanged, based on the overrides that are already proven in this repo's `orch.toml`.
- Detection that is deterministic, offline and cheap to test with `tmp_path` and a temporary git repo.

**Non-Goals:**
- Built-in single-repo mode in the dispatcher. That is the `single-repo-mode` change, which lands after this one and drops the overrides from the template (its Decision 7).
- Detection of tools, notes directories, ADR folders or OpenSpec usage. Those keep the template defaults, with comments.
- Interactive prompts during `init`.

## Decisions

1. **Two template files instead of one generated in code.**
   - `templates/orch.toml` becomes the single-repo template, with `$repo`, `$base_branch` and `$test_command` placeholders filled by `string.Template.substitute`.
   - `templates/orch-workspace.toml` holds the multi-repo template and is copied verbatim, as today.
   - This keeps the TOML readable and diffable, and matches the existing `Template` use for prompts. The alternative was to build the TOML from dicts in Python. The stdlib has no TOML writer, and comments would be lost.
   - The single-repo template must contain no other `$`. Use `substitute` (not `safe_substitute`), so that a stray placeholder fails loudly in tests.

2. **Values are TOML-escaped before substitution.** A small helper writes each value as a TOML basic string:
   - escape `\` and `"`
   - reject control characters with a clear error

   The template has the quotes inside the placeholder value, for example `path = $repo`, and the helper returns the quoted string. This fulfils the "detected values are data" requirement. The guard is a test that writes a directory name containing `"` and `\` and parses the result with `tomllib`.

3. **Base branch from local refs only.**
   - Run `git rev-parse --verify --quiet refs/heads/<name>` for `develop`, `main` and `master`.
   - Otherwise use `git symbolic-ref --short -q HEAD`.
   - If that fails too (not a repo, no commits), fall back to `main` and print a warning.
   - Use `util.git(..., check=False)`, with an argument list and no shell.
   - Not chosen: `origin/HEAD`. It may be unset, and it would make the result depend on the state of a remote.

4. **Gate detection as an ordered rule table:** a tuple of `(predicate, command)` pairs, first match wins.
   - "pyproject mentions ruff" means `ruff` appears in the text of `pyproject.toml`. A substring check catches `[tool.ruff]`, a `ruff` dev dependency, and both together.
   - Not chosen: parsing with `tomllib` and checking specific keys. It is stricter but would miss ruff used only through a dependency group or a pre-commit hook.
   - The order follows the request. A Python repo with both ruff and pre-commit gets the ruff gate, which is what this repo uses.

5. **The single-repo template mirrors this repo's `orch.toml`:**
   - repo-level roles plus the four system-name overrides
   - `reference = "none"` for the architect roles, since there is nothing else to reference
   - the same tools block as today

   `contracts_file` and `schemas_dir` are left empty. The `openspec_*` keys stay commented out.

6. **Neutral names in the workspace template:**
   - `my-system` as the system repo, with `my-app` and `my-lib` as project repos
   - notes that describe the *kind* of repo, for example "Library consumed by my-app"
   - the commented `[repos.beads-orch]` block stays, because it documents self-hosting, and `docs/extending.md` refers to it

7. **One denylist guard test.** `tests/test_init.py` holds a module-level `DENYLIST = ("csaf", "kunbus", "apt-inventory", "package_finder", "keycloak")`. The test does three things:
   - reads every file under `importlib.resources.files("beads_orch") / "prompts"` and `/ "templates"`
   - adds the output of both init modes, run in a `tmp_path` repo with a neutral name
   - asserts a case-insensitive regex finds no match, and reports the file and the match on failure

   The test fixtures under `tests/` are deliberately not scanned (see the proposal's out-of-scope list).

## Risks / Trade-offs

- [Changing the default of `orch init` surprises users who expect the multi-repo file] → The console message says which mode was written and mentions `--workspace`. A `changed` changelog fragment covers it. Existing `orch.toml` files are untouched, because `init` refuses to overwrite without `--force`.
- [Role overrides in the template become stale once single-repo mode is built in] → A comment in the template marks the override block as temporary, the same wording as in this repo's `orch.toml`. Removing it belongs to the `single-repo-mode` change. The spec only requires the repo roles and forbids roles at level system, so it holds with and without the overrides.
- [The substring ruff check gives a false positive, for example the word "ruff" in a description] → It is acceptable: the user edits the gate anyway, and the console output shows the detected gate.
- [A denylist misses future leaks] → It catches the known names. Reviewers remain the main defence. The denylist is easy to extend.

## Migration Plan

No migration. Existing workspaces keep their `orch.toml`. Users who relied on `orch init` for the multi-repo skeleton now run `orch init --workspace`.
