# ADR-0068: Bash completion loads without a profile line, through a static loader in the wheel

Status: Accepted · Date: 2026-10-29 · Candidate `beads-orch-wtjw` · Spec `openspec/changes/completion-autoload` · Amends ADR-0023 (bash completion without a profile line, through a static loader in the wheel) · Builds on ADR-0004 (stdlib-only runtime package), ADR-0035 (optional extras), ADR-0044 Decision 5 (functional rules go to OpenSpec specs) · Amended by ADR-0077 (three static argcomplete loaders for bash, zsh and fish replace the `eval` loader; Decision 3 is kept)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0077](0077-completion-ids.md) (D1, D2, D4): eval loader replaced by three static argcomplete loaders; D3 kept.

## Context

- **Tab completion needs a manual step today.** `orch completion bash` (ADR-0023, since 2026-10-17) prints the script. The README and `docs/development.md` tell the user to run `source <(orch completion bash)` or to add that line to `~/.bashrc`. Without the line, `orch <Tab>` completes only file names. The user asked on 2026-10-20 (`beads-orch-wtjw`) that completion work right after installing.
- **bash-completion already looks where an install can put a file.** In bash-completion 2.16 (the devcontainer's `bash-completion 1:2.16.0-7`), `_comp_load` searches for a file `<cmd>` or `<cmd>.bash` in these places:
  - `~/.local/share/bash-completion/completions`;
  - its own `completions` directory;
  - `<prefix>/share/bash-completion/completions` for each `bin` directory of the typed path, of the command's real path and of `$PATH`;
  - `$XDG_DATA_DIRS/bash-completion/completions`.

  The command's real path covers pipx: `/usr/local/py-utils/bin/orch` is a symlink into `/usr/local/py-utils/venvs/beads-orch/bin/orch`. Today no such file exists. `/usr/local/py-utils/venvs/beads-orch/share` and `~/.local/share/bash-completion` are both missing.
- **Measured (2026-10-29, offline):** a temporary prefix had `venv/bin/orch` (a stand-in that runs this checkout's `beads_orch.cli`), `bin/orch` as a symlink to it, and a one-line loader at `venv/share/bash-completion/completions/orch`. A `bash --norc` that loaded only `/usr/share/bash-completion/bash_completion` then got `complete -o default -F _orch orch` from `_comp_load orch` (exit 0), and `orch ap` completed to `approve`. With a stand-in `orch` that exits 2, `_comp_load` returned 1, registered nothing and printed nothing.
- **No saving is claimed.** The change removes one setup step. It claims no time or process saving.

This ADR takes the candidate `beads-orch-wtjw`.

Facts the decisions rely on (`pyproject.toml`, `src/beads_orch/cli.py`, `src/beads_orch/templates/completion.bash`, `/usr/share/bash-completion/bash_completion` 2.16, `.devcontainer/post-create.sh`; ADR-0004, ADR-0023, ADR-0035; 2026-10-29):

- **Build.** The build uses hatchling (`hatchling>=1.24,<2`, `hatch-vcs`). `[tool.hatch.build.targets.wheel]` has `packages = ["src/beads_orch"]` and no `shared-data`. There is no sdist target table, so the sdist takes every file git does not ignore. `dependencies = []`.
- **The completion today.** `cmd_completion` prints `render_bash(build_parser())`, which fills the package template `templates/completion.bash`. The script ends with `complete -o default -F _orch orch`. `_orch_values` calls `command orch __complete <kind>`, so dynamic values already come from the `orch` on `$PATH`. `orch completion` has `needs_config=False`, reads no config and writes nothing. ADR-0023 rejected a completion script that is generated at build time or checked in, because it would drift from the parser.
- **How bash-completion 2.16 loads a completion.** `_comp_load <cmd>` builds a directory list:
  1. the user directory (`$BASH_COMPLETION_USER_DIR` or `${XDG_DATA_HOME:-~/.local/share}/bash-completion/completions`);
  2. its own `completions` directory;
  3. `<d>/../share/bash-completion/completions` for each `bin` or `sbin` directory `<d>` of the typed absolute path, of the command's real path (`_comp_realcommand`, which follows symlinks) and of `$PATH`;
  4. `${XDG_DATA_DIRS:-/usr/local/share:/usr/share}/bash-completion/completions`.

  It sources the first file named `<cmdname>` or `<cmdname>.bash` with `. "$compfile" "$cmd" "$@"`. It accepts the result when `complete -p -- "$cmd"` or `complete -p -- "$cmdname"` succeeds. A typed path counts too: the completion of `orch` is then also used for `/x/bin/orch`. The loader runs only for a command that has no completion yet.
- **Where installs put shared data.** A wheel's `<name>.data/data/` files go below the scheme's data root:
  - pipx: the venv, `/usr/local/py-utils/venvs/beads-orch/share/...` in the devcontainer, reached through step 3 by the real path of the `bin/orch` symlink;
  - `pip --user`: `~/.local/share/...`, step 1;
  - a system pip: `/usr/local/share/...`, step 4;
  - a plain venv: `<venv>/share/...`, step 3 when the venv's `bin` is on `$PATH` or `orch` is typed with its path.

Goals: completion works on the first Tab after installing orch with pip, `pip --user` or pipx where bash-completion is loaded; the loaded script is always the installed orch's, rendered from its parser; no code is added to `beads_orch`, no dependency, no install-time action.

Non-goals: shells other than bash (zsh keeps `bashcompinit` and the manual line); writing into the user's profile, or checking the setup in `orch doctor`; changing the completion script or `orch __complete`.

Out of scope (proposal): a doctor check that reports whether bash-completion would find the loader (the candidate calls it optional; it would have to copy bash-completion's search order, which differs between versions); zsh and fish loaders; editing `~/.bashrc` or any other file outside the install prefix (orch never writes into the user's profile); removing an existing `source <(orch completion bash)` line from a profile (it keeps working, because bash-completion runs a loader only for a command without a completion).

### Requirement numbers

ADR-0044 Decision 5: functional rules go to OpenSpec specs. The ADDED requirements have the reserved ids REQ-353 and REQ-354, class `spec` in the Requirement index of `docs/security/threat-model.md`; tests are named `test_req353_…` and `test_req354_…`. ADR-0068 was reserved the same way. No new `R-` id.

| ID | Class | Requirement | Capability |
|---|---|---|---|
| REQ-353 | `spec` | The wheel ships a bash completion loader | `cli-help` |
| REQ-354 | `spec` | The loader loads only the installed orch and stays silent | `cli-help` |

## Decision

### 1. A static loader as wheel shared data (REQ-353)

`pyproject.toml` gets:

```toml
[tool.hatch.build.targets.wheel.shared-data]
"completions/bash/orch" = "share/bash-completion/completions/orch"
```

The installed file name is `orch`, without `.bash`. bash-completion tries `orch` first, and distribution packages use that name too. pip, `pip --user` and pipx then install it below the install prefix, where bash-completion looks on the first Tab.

Rejected:

- **A rendered script in the wheel**, generated at build time by a hatch build hook. ADR-0023 already rejected a build-time script because it drifts from the parser, and it would miss plugin-free and future parser changes. A build hook would also add build-time code.
- **Writing the file at first run or through `orch completion --install`.** orch would write outside its data directory into the user's home on its own. That needs a new command and a choice of directory, which bash-completion already makes.
- **Package data under `src/beads_orch/`.** bash-completion never looks inside site-packages. Only the wheel's data scheme lands in the prefix directories it searches.

### 2. The source file is `completions/bash/orch` at the repo root (REQ-353)

A top-level `completions/` directory holds the file. A later shell can get its own subdirectory (`completions/zsh/_orch`) without a new layout. The sdist takes it, because there is no sdist include list. The file has a comment header naming ADR-0068, and one command.

Rejected:

- **`share/bash-completion/completions/orch` in the repo**, mirroring the install path. That puts a `share/` directory at the repo root that looks like an install tree.
- **`src/beads_orch/templates/`.** Rejected by Decision 1 (package data is never searched).

### 3. The loader runs `command orch`, not `"$1"` (REQ-354)

The loader's only command is:

```bash
eval -- "$(command orch completion bash 2>/dev/null)"
```

bash-completion passes the typed command as `$1`. That can be a relative path like `./orch` in an untrusted checkout. Running `"$1"` would start that program on a Tab press, before the user pressed Enter. `command orch` runs the `orch` of `$PATH`, the same program `_orch_values` already calls, and bypasses shell functions and aliases. bash-completion then copies the completion registered for `orch` to the typed path.

Rejected:

- **`"$1" completion bash`** (the candidate's first idea). It matches the completion to a specific typed install, but it runs a program the user only typed. Matching gains little, because the values come from the `orch` of `$PATH` anyway.

### 4. Silent on every failure (REQ-354)

`2>/dev/null` hides the errors of a missing or old `orch`. `eval -- ""` then registers nothing, and bash-completion goes on to its next directory or its fallback, as the measurement showed (`_comp_load` returns 1, no output). The loader has no `set -e` and no `exit`, because it is sourced into the user's interactive shell.

Rejected:

- **A fallback in the loader to `complete -o default orch`.** It would hide that the completion failed, and bash-completion's default already completes file names.

### 5. The manual way stays, and the docs say when it is needed

`orch completion bash`, its output, ADR-0023's rules for the script (validated words, no `eval` and no `compgen -W` on values) and REQ-124/REQ-125 stay unchanged. The `eval` of the loader evaluates only `orch`'s own script, as `source <(orch completion bash)` does. It never evaluates a completion value. The README section "Shell completion" reads:

- with bash-completion 2.x loaded, completion works right after installing;
- `source <(orch completion bash)` is needed for bash without bash-completion, for zsh (through `bashcompinit`) and for installs whose prefix bash-completion does not search, such as a venv whose `bin` is not on `$PATH`;
- a profile line that already exists keeps working.

Rejected:

- **Dropping the manual line from the docs.** Shells without bash-completion still need it.

### Compatibility

- **Contract surface.** New: one data file of the wheel, `share/bash-completion/completions/orch`. Nothing else: no `orch.toml` key, `state.json` field, result-file field, journal field, hook event, kind, label, CLI command or option, doctor check, module of `beads_orch` or dependency. `tests/fakes/` is unchanged. One `added` fragment (written by the docs task).
- **ADR-0004 and ADR-0035.** `dependencies = []` stays. The loader is a data file outside the package `beads_orch`; the package stays standard library only.
- **Prompts.** No bundled prompt changes.
- **Not BREAKING.** This ADR amends ADR-0023: bash completion loads without a profile line, through a static loader in the wheel. `orch completion bash` and its output are unchanged.

## Invariants

- **No runtime dependency (ADR-0004, ADR-0035).** `dependencies = []` stays. The loader is a data file outside `beads_orch`, and the unit test checks both.
- **No push, no branch move, hooks never stop the loop.** Untouched. The change touches the build configuration, one data file, tests and docs.
- **Agent output and ticket text never become code.** Untouched. The loader evaluates only the script `orch completion bash` renders from the parser, whose words ADR-0023 validates. Completion values stay literal (REQ-124, REQ-125).
- **No `shell=True`.** No Python code changes. The tests start `bash` with an argument list, like `tests/integration/test_completion.py` does.
- **Nothing runs at install time or inside `orch run`.** On a Tab press, the loader runs only `orch completion bash`, which reads no config and writes nothing (ADR-0023).

## Consequences and risks

| Risk | Treatment |
|---|---|
| **Older bash-completion versions** may not search the command's real path, so a pipx install would not be found there. | The manual line still works, and the docs name it. The Workflow follow-up checks the devcontainer install and, on a host before 2.12, whether a pipx install is found. |
| **Editable installs (`pip install -e .`).** Whether hatchling's editable wheel installs the shared data is not measured here. | The docs promise the loader only for normal installs; the Workflow follow-up records what an editable install does. |
| **A slow `orch completion bash`** delays the first Tab of each shell. | Only the first Tab: bash-completion keeps the result for the rest of the session. |
| **Two installs of orch.** The loader found next to one install loads the script of the `orch` on `$PATH`. | This is the same program that serves the values and that runs when the user presses Enter (Decision 3). |
| **A user without bash-completion.** | Sees no change; the manual line stays documented (Decision 5). |

Positive consequences: completion works on the first Tab after `pip install`, `pip install --user` or `pipx install` where bash-completion is loaded, with no profile edit; the loaded script is always rendered from the installed parser, so it cannot drift.

Security (the threat-model assessment is a separate part of task 1.1, owned by the security architect): no new trust-boundary crossing, no new class of untrusted input, no new `security` REQ and no new `R-` id. On a Tab press, the loader runs the `orch` of `$PATH`, never a typed path (Decision 3). It evaluates only the script that `render_bash` renders from validated words (ADR-0023), and completion values stay literal (REQ-124, REQ-125). This ADR names REQ-353 and REQ-354; it does not implement them.

## Implementation guidance

The tickets are the tasks of `openspec/changes/completion-autoload/tasks.md`; each names its files and its `TEST:` command.

| Task | Decisions | Files | Proving tests |
|---|---|---|---|
| 1.1 | all | this ADR, `docs/adr/0023-orch-doctor-and-check-registry.md`, `docs/decisions.md`, `docs/security/threat-model.md` | `tests/unit/test_req_index.py` and the doc checks |
| 2.1 | 1, 2, 4 | `completions/bash/orch` (new), `pyproject.toml`, `tests/unit/test_completion_loader.py` (new) | `test_req353_build_mapping`, `test_req353_loader_text` |
| 2.2 | 3, 4 | `tests/integration/test_completion.py` | `test_req354_loader_same_as_manual`, `test_req354_typed_path_not_run`, `test_req354_missing_or_failing_orch` (no `orch` on `$PATH`; `orch` writes to stderr and exits 2), `test_req353_found_by_bash_completion` (skipped without `/usr/share/bash-completion/bash_completion`) |
| 3.1 | 5 | `README.md`, `docs/development.md`, `docs/architecture.md`, `changelog.d/+completion-autoload.added.md` | existing doc tests (`tests/unit/test_docs_site.py`), towncrier draft |
| 4.1 | all | fixes only | full gate, `openspec validate completion-autoload --strict` |

The loader file `completions/bash/orch`:

```bash
# bash-completion loader for orch (ADR-0068).
# bash-completion sources this file on the first Tab after `orch`;
# it loads the completion that the orch on $PATH renders.
eval -- "$(command orch completion bash 2>/dev/null)"
```

- Exactly one non-comment line, no shebang, no `set -e`, no `exit`, no other command (Decision 4). The test `test_req353_loader_text` checks that the non-comment, non-empty lines are exactly the command line, and that it names no subcommand of `build_parser()` other than `completion`.
- `pyproject.toml` changes only by the `shared-data` table of Decision 1; `test_req353_build_mapping` reads it with `tomllib` and checks the table is exactly `{"completions/bash/orch": "share/bash-completion/completions/orch"}` and `project.dependencies == []`.
- Error paths: a missing, old or failing `orch` gives empty output and no registration; bash-completion falls back as before (Decision 4). There is no Python error path, because no module of `beads_orch` changes.
- The integration tests use a stand-in `orch` (a `sh` script that `exec`s `sys.executable` on `beads_orch.cli.main` with `PYTHONPATH` set to the checkout's `src`) first on a temporary `$PATH`, and reuse `run_bash` and `needs_bash` of `tests/integration/test_completion.py`. No wheel is built in the tests (the gate venv has no hatchling, and the change adds no dependency). No e2e test: no loop behaviour changes.
- Mark task 2.1 (changes what the install puts on the host and what bash evaluates on a Tab press) `security-sensitive`.
- `tests/fakes/` does not change; no existing test changes its expectations, and none is weakened.

## Migration

1. Nothing to migrate. After an upgrade, the file appears below the install prefix.
2. A `source <(orch completion bash)` line in a profile keeps working and may stay.
3. Rollback: revert the change. A reinstall of an older version removes the file, because pip records it in `RECORD`.

For this repo (`tasks.md` "Workflow follow-up"): close candidate `beads-orch-wtjw` with the change; after the release that ships the loader, reinstall the devcontainer's pipx orch from the release tag, check that `/usr/local/py-utils/venvs/beads-orch/share/bash-completion/completions/orch` exists and that `orch ap<Tab>` completes to `approve` in a new shell without the profile line; record whether `pip install -e ".[dev]"` installs the loader; on a host with bash-completion before 2.12, check whether a pipx install is found.
