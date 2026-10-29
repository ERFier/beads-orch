# Design

## Context

The decisions rely on these facts (`pyproject.toml`, `src/beads_orch/cli.py`, `src/beads_orch/templates/completion.bash`, `/usr/share/bash-completion/bash_completion` 2.16, `.devcontainer/post-create.sh`; ADR-0004, ADR-0023, ADR-0035; 2026-10-29):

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
- **The measurement in the proposal's Why** ran this loop by hand on a temporary pipx-like layout, both with a working and with a failing `orch`.

Goals:
- Completion works on the first Tab after installing orch with pip, `pip --user` or pipx where bash-completion is loaded.
- The loaded script is always the installed orch's, rendered from its parser.
- No code is added to `beads_orch`, no dependency, no install-time action.

Non-goals:
- Shells other than bash. zsh keeps `bashcompinit` and the manual line.
- Writing into the user's profile, or checking the setup in `orch doctor`.
- Changing the completion script or `orch __complete`.

### Requirement numbers

ADR-0044 Decision 5 puts functional rules into OpenSpec specs. The ADDED requirements get the reserved ids REQ-353 and REQ-354 (reserved with `orch-agent ids REQ-`), each with class `spec` in the threat model's Requirement index. The ADR number ADR-0068 is reserved.

| ID | Requirement | Capability |
|---|---|---|
| REQ-353 | The wheel ships a bash completion loader | cli-help |
| REQ-354 | The loader loads only the installed orch and stays silent | cli-help |

## Decisions

### Decision 1: A static loader as wheel shared data

`pyproject.toml` gets:

```toml
[tool.hatch.build.targets.wheel.shared-data]
"completions/bash/orch" = "share/bash-completion/completions/orch"
```

The installed file name is `orch`, without `.bash`. bash-completion tries `orch` first, and distribution packages use that name too.

*Rejected:*
- **A rendered script in the wheel**, generated at build time by a hatch build hook. ADR-0023 already rejected a build-time script because it drifts from the parser, and it would miss plugin-free and future parser changes. A build hook would also add build-time code.
- **Writing the file at first run or through `orch completion --install`.** orch would write outside its data directory into the user's home on its own. That needs a new command and a choice of directory, which bash-completion already makes.
- **Package data under `src/beads_orch/`.** bash-completion never looks inside site-packages. Only the wheel's data scheme lands in the prefix directories it searches.

### Decision 2: The source file is `completions/bash/orch` at the repo root

A top-level `completions/` directory holds the file. A later shell can get its own subdirectory (`completions/zsh/_orch`) without a new layout. The sdist takes it, because there is no sdist include list. The file has a comment header naming ADR-0068, and one command.

*Rejected:* `share/bash-completion/completions/orch` in the repo, mirroring the install path. That puts a `share/` directory at the repo root that looks like an install tree. `src/beads_orch/templates/` is rejected by Decision 1.

### Decision 3: The loader runs `command orch`, not `"$1"`

The loader's only command is:

```bash
eval -- "$(command orch completion bash 2>/dev/null)"
```

bash-completion passes the typed command as `$1`. That can be a relative path like `./orch` in an untrusted checkout. Running `"$1"` would start that program on a Tab press, before the user pressed Enter. `command orch` runs the `orch` of `$PATH`, the same program `_orch_values` already calls, and bypasses shell functions and aliases. bash-completion then copies the completion registered for `orch` to the typed path.

*Rejected:* `"$1" completion bash` (the candidate's first idea). It matches the completion to a specific typed install, but it runs a program the user only typed. Matching gains little, because the values come from the `orch` of `$PATH` anyway.

### Decision 4: Silent on every failure

`2>/dev/null` hides the errors of a missing or old `orch`. `eval -- ""` then registers nothing, and bash-completion goes on to its next directory or its fallback, as the measurement showed (`_comp_load` returns 1, no output). The loader has no `set -e` and no `exit`, because it is sourced into the user's interactive shell.

*Rejected:* a fallback in the loader to `complete -o default orch`. It would hide that the completion failed, and bash-completion's default already completes file names.

### Decision 5: The manual way stays, and the docs say when it is needed

`orch completion bash`, its output, ADR-0023's rules for the script (validated words, no `eval` and no `compgen -W` on values) and REQ-124/REQ-125 stay unchanged. The `eval` of the loader evaluates only `orch`'s own script, as `source <(orch completion bash)` does. It never evaluates a completion value. The README section "Shell completion" reads:

- with bash-completion 2.x loaded, completion works right after installing;
- `source <(orch completion bash)` is needed for bash without bash-completion, for zsh (through `bashcompinit`) and for installs whose prefix bash-completion does not search, such as a venv whose `bin` is not on `$PATH`;
- a profile line that already exists keeps working.

*Rejected:* dropping the manual line from the docs. Shells without bash-completion still need it.

## Invariants

- **No runtime dependency (ADR-0004, ADR-0035).** `dependencies = []` stays. The loader is a data file outside `beads_orch`, and the unit test checks both.
- **No push, no branch move, hooks never stop the loop.** Untouched. The change touches the build configuration, one data file, tests and docs.
- **Agent output and ticket text never become code.** Untouched. The loader evaluates only the script `orch completion bash` renders from the parser, whose words ADR-0023 validates. Completion values stay literal (REQ-124, REQ-125).
- **No `shell=True`.** No Python code changes. The tests start `bash` with an argument list, like `tests/integration/test_completion.py` does.

## Risks / Trade-offs

- **Older bash-completion versions** may not search the command's real path, so a pipx install would not be found there. The manual line still works, and the docs name it. The Workflow follow-up checks the devcontainer install.
- **Editable installs (`pip install -e .`).** Whether hatchling's editable wheel installs the shared data is not measured here. The docs promise the loader only for normal installs, and the Workflow follow-up records what an editable install does.
- **A slow `orch completion bash`** delays only the first Tab of each shell. bash-completion keeps the result for the rest of the session.
- **Two installs of orch.** The loader found next to one install loads the script of the `orch` on `$PATH`. This is the same program that serves the values and that runs when the user presses Enter.
- **A user without bash-completion** sees no change.

## Migration Plan

1. Nothing to migrate. After an upgrade, the file appears below the install prefix.
2. A `source <(orch completion bash)` line in a profile keeps working and may stay.
3. Rollback: revert the change. A reinstall of an older version removes the file, because pip records it in `RECORD`.
