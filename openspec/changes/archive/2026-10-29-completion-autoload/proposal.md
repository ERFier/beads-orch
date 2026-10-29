# Proposal

## Why

- **Tab completion needs a manual step today.** `orch completion bash` (ADR-0023, since 2026-10-17) prints the script. The README and `docs/development.md` tell the user to run `source <(orch completion bash)` or to add that line to `~/.bashrc`. Without the line, `orch <Tab>` completes only file names. The user asked on 2026-10-20 (`beads-orch-wtjw`) that completion work right after installing.
- **bash-completion already looks where an install can put a file.** In bash-completion 2.16 (the devcontainer's `bash-completion 1:2.16.0-7`), `_comp_load` searches for a file `<cmd>` or `<cmd>.bash` in these places:
  - `~/.local/share/bash-completion/completions`;
  - its own `completions` directory;
  - `<prefix>/share/bash-completion/completions` for each `bin` directory of the typed path, of the command's real path and of `$PATH`;
  - `$XDG_DATA_DIRS/bash-completion/completions`.
  The command's real path covers pipx: `/usr/local/py-utils/bin/orch` is a symlink into `/usr/local/py-utils/venvs/beads-orch/bin/orch`. Today no such file exists. `/usr/local/py-utils/venvs/beads-orch/share` and `~/.local/share/bash-completion` are both missing.
- **Measured (2026-10-29, offline):** a temporary prefix had `venv/bin/orch` (a stand-in that runs this checkout's `beads_orch.cli`), `bin/orch` as a symlink to it, and a one-line loader at `venv/share/bash-completion/completions/orch`. A `bash --norc` that loaded only `/usr/share/bash-completion/bash_completion` then got `complete -o default -F _orch orch` from `_comp_load orch` (exit 0), and `orch ap` completed to `approve`. With a stand-in `orch` that exits 2, `_comp_load` returned 1, registered nothing and printed nothing.
- **No saving is claimed.** The change removes one setup step. It claims no time or process saving.

This change takes the candidate `beads-orch-wtjw`.

Candidates: beads-orch-wtjw

## What Changes

- **A static loader file ships in the wheel.** The file is `completions/bash/orch` in the repo. `pyproject.toml` maps it to `share/bash-completion/completions/orch` with hatchling's `[tool.hatch.build.targets.wheel.shared-data]`. pip, `pip --user` and pipx then install it below the install prefix, where bash-completion looks on the first Tab.
- **The loader renders nothing itself.** Its one command is `eval -- "$(command orch completion bash 2>/dev/null)"`, so it always loads the completion of the installed orch. It runs the `orch` found through `$PATH`, which is also the one the script's `_orch_values` calls. It never runs the path typed on the command line (design Decision 3).
- **The manual way stays.** `orch completion bash` and its output stay unchanged. The docs keep `source <(orch completion bash)` for shells without bash-completion, for zsh through `bashcompinit`, and for installs whose prefix bash-completion does not search.
- **Docs:**
  - the "Shell completion" section of `README.md`, the setup paragraph of `docs/development.md` and the "Doctor and completion" bullet of `docs/architecture.md` explain the loader;
  - ADR-0068 and its line in `docs/decisions.md`;
  - the REQ index lines and an assessment paragraph in `docs/security/threat-model.md`;
  - one `added` fragment.

New: the data file `share/bash-completion/completions/orch` of the wheel. No new `orch.toml` key, `state.json` field, result-file field, journal field, hook event, kind, label, CLI command or option, doctor check, module of `beads_orch` or dependency. `dependencies = []` stays (ADR-0004): the loader is a data file outside the package. Not BREAKING.

Out of scope:
- A doctor check that reports whether bash-completion would find the loader. The candidate calls it optional. It would have to copy bash-completion's search order, which differs between versions.
- zsh and fish loaders. zsh keeps `bashcompinit` with the manual line, and fish gets nothing new.
- Editing `~/.bashrc` or any other file outside the install prefix. orch never writes into the user's profile.
- Removing an existing `source <(orch completion bash)` line from a profile. It keeps working: bash-completion runs a loader only for a command without a completion.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `cli-help`:
  - the wheel ships a bash completion loader (REQ-353);
  - the loader loads the installed orch's completion, runs only `orch` from `$PATH` and stays silent when it fails (REQ-354).

## Impact

- **Code:** `pyproject.toml` (the `shared-data` table) and the new file `completions/bash/orch`. No module of `src/beads_orch` changes, and `src/beads_orch/templates/completion.bash` stays as it is.
- **Tests:** offline.
  - `tests/unit/test_completion_loader.py` (new): the build mapping and the loader's text.
  - `tests/integration/test_completion.py` (extended): the loader in `bash`, with and without the host's bash-completion, using a stand-in `orch` on a temporary `$PATH`.
  - No e2e test, and `tests/fakes/` is unchanged. No existing test changes its expectations.
- **Docs:** ADR-0068, `docs/decisions.md`, `docs/security/threat-model.md`, `README.md`, `docs/development.md`, `docs/architecture.md`, `changelog.d/+completion-autoload.added.md`.
- **Invariants:** the change runs nothing at install time and nothing inside `orch run`. It does not touch pushes, merges, branch moves or hooks. On a Tab press, the loader runs only `orch completion bash`, which reads no config and writes nothing (ADR-0023).
