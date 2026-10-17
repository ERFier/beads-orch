# Proposal

## Why

Whether orch can run on a host or in a container shows up only as failed attempts today. Each problem cost agent runs before a human found it.

- **Windows (2026-10-06/07):** MSYS2 bash before Git Bash, `~` and the working directory in MSYS2 login shells, Git Bash without `/usr/bin`, `bin/` vs `Scripts/` in venvs, a relative `PYTHONPATH`, a removed `codex --full-auto` flag, a codex sandbox user without access to `bd.exe`.
- **This devcontainer (2026-10-16):** two stale editable installs (`~/.local/bin/orch`, an `orch` script in the gate venv) pointed at removed worktrees. The first one came first on `PATH`, so `orch` failed with `ModuleNotFoundError`; a gate venv without `pytest-xdist` stopped an agent run (question `08l.22`).
- **Preflight is narrow:** `orch run` checks that programs resolve and that the gate shell keeps its working directory (ADR on gate preflight). It does not check versions, logins, databases, the gate tools or the install itself, and there is no command a human runs before the first `orch run`.
- **The CLI does not explain itself:** `orch --help` describes a two-level dispatcher from before single-repo mode, 10 of the subcommands have no help line, most options have none, and there is no shell completion.
- **Later changes need a place for checks:** approval-policy (`beads-orch-xfl`) may push review branches and open pull/merge requests, which makes remote access a runtime dependency to check; containers (`beads-orch-yjj`) and remote hosts (`beads-orch-4bz`, `beads-orch-vws`) need the same command to validate an image or a host.

This change takes the candidates `beads-orch-cz3` (orch-doctor), `beads-orch-p55` (cli-help-and-completion) and `beads-orch-4om` (windows-support-docs).

## What Changes

- **`orch doctor`:** read-only checks, one line per check with `ok`, `warn` or `fail` and a fix hint, exit code 1 when any check fails:
  - Python and orch version; the `orch` on `PATH` is the installed one and imports (no stale editable install first on `PATH`); config loads and validates.
  - git version; every repo path is a git repo with its base branch; worktree and snapshot roots writable.
  - gate shell resolves and keeps the working directory (the preflight checks); with `--gate`, each repo's `gate_setup` runs and the first program of its gate commands resolves in that environment.
  - `bd` on `PATH` with a Dolt-based version; each repo's database readable.
  - `openspec` when a repo uses OpenSpec archives or validation.
  - every configured tool: executable found, version printed, login status where the CLI offers one; `--live` sends a one-line prompt (costs tokens, off by default).
  - Windows only: `PATH` order (Git `bin` before MSYS2) and shell specifics as warnings.
- **Checks are a registry:** each check is a named function with a scope (host, repo, tool) that later changes and plugins add to; `orch doctor --list` shows them and `--only <name>` runs one. Preflight at `orch run` start uses the same functions for its subset.
- **Help:** a current description, a help line for every subcommand and option, and an epilog with the usual flow (plan → run → questions/answer → approve, status, logs, metrics). A test fails when a subcommand or option has no help.
- **Completion:** `orch completion bash` prints a completion script generated from the parser (stdlib only). A hidden `orch __complete <kind>` reads local state for dynamic values: open question ids, approvable ticket ids, paused providers, prompt names, change names. zsh through `bashcompinit`.
- **Windows docs:** a section in the README and `docs/development.md` with the pitfalls above and the WSL2 alternative, pointing at `orch doctor`.

## Capabilities

### New Capabilities

- `workspace-doctor`: the `orch doctor` command, its checks, the check registry and its use by preflight.
- `cli-help`: help text for every subcommand and option, and shell completion.

### Modified Capabilities

None. Preflight keeps its behaviour; it only shares the check functions.

## Impact

- **Code:** new `doctor.py` with the registry and checks, `preflight.py` built on it, `cli.py` (`doctor`, `completion`, `__complete`, help texts).
- **Docs:** README (`orch doctor`, completion, Windows), `docs/development.md`, `docs/extending.md` (adding a check from a plugin), an ADR.
- **Security:** checks run only fixed argument lists (`--version`, login-status subcommands); `--gate` runs the configured `gate_setup` through the gate shell, as a gate does; completion prints ids from local state and never evaluates them.
- **Out of scope:** `orch setup` that fixes problems, the remote-access check (added by approval-policy), container image checks (added by orch-containers).
