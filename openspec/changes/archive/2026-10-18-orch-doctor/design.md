# Design

## Context

- `preflight.check(cfg)` resolves `bd`, `git`, every configured tool's program and the first word of `openspec_archive`/`openspec_validate`, and probes the gate shell's working directory (`_shell_probe`); it prints failures and exits 2. `preflight.shell_check` runs the shell part alone.
- Plugins already register strategies and hooks (`docs/extending.md`); a hook never stops the loop.
- `cli.build_parser` defines the subcommands with `argparse`; 10 of them (`plan`, `run`, `ask`, `backlog`, `questions`, `answer`, `pending`, `approve`, `notify`, `status`) have no help line and most options have none.

## Goals / Non-Goals

**Goals:**
- One place for environment checks, used by `orch doctor`, by preflight and by later changes (remote access, container images).
- Completion without a new dependency (ADR-0004).

**Non-Goals:**
- Fixing problems (`orch setup`), installing tools or editing `PATH`.
- zsh/fish/PowerShell scripts of their own; zsh uses `bashcompinit`.
- Checking remote access or container images; those changes add their own checks.

## Decisions

### 1. A check registry

`doctor.Check(name, scope, fn)` where `scope` is `host`, `repo` or `tool`, and `fn(ctx) -> list[Result]` with `Result(status, message, hint)`. `register(check)` adds one; names are unique (a second registration with the same name raises at load). Built-in checks register at import; plugins call `register` from their entry point. `run(ctx, only=None, deep=False, live=False)` calls each check per scope item, catches every exception into a `fail` result, and returns the results in registration order.

*Alternative:* hooks (`hooks.emit`) for checks. Rejected: hooks return nothing and cannot report a status.

### 2. Preflight on the registry

Preflight runs the checks `programs` and `gate-shell` through the registry and keeps its own output format and exit code 2. Its behaviour stays as specified in `environment-failures`.

### 3. Install check

The check walks `PATH` for `orch` (and `orch.exe`), runs the first one with `--version` (argument list, timeout 10 s) and reads each candidate's shebang interpreter; an editable install is detected by a `direct_url.json` with `"editable": true` in the interpreter's site-packages for `beads-orch`. It reports the paths, never removes anything.

### 4. Version and login probes

Fixed argument lists per program: `git --version`, `bd version`, `openspec --version`, and per strategy a `version_argv` and optional `login_argv` (Claude Code: `claude --version`, `claude auth status` if the installed CLI offers it, checked through `--help` output first; Codex: `codex --version`, `codex login status`). Output is parsed as untrusted text: only a version pattern and an exit code are used. Timeout 10 s each.

### 5. Gate and live checks behind flags

`--gate` runs `gate_setup` and `command -v <first program>` of each gate command through the gate shell in a temporary directory; `--live` runs each tool with the one-line prompt `Reply with OK.` and a 120 s timeout. Both are off by default because they run project code or cost tokens.

### 6. Help and completion from the parser

Help texts live next to each `add_parser`/`add_argument`. A unit test walks the parser and fails for any public subcommand or argument without help. `orch completion bash` renders a script from a template with the subcommand and option lists taken from the parser at runtime; dynamic values come from `orch __complete <kind>` (hidden from help), which reads `.orchestra/questions`, state and `bd ready` with all errors suppressed.

## Risks / Trade-offs

- [Login probes differ between CLI versions] → probe only when `--help` lists the subcommand; otherwise `warn: login status unknown`.
- [`--gate` runs project code] → off by default, documented as running the configured `gate_setup` exactly like a gate.
- [Completion latency through `bd ready`] → only for `approve`, cached for 10 s in the data directory.

## Migration Plan

Nothing to migrate. Preflight output and exit codes stay the same; `orch doctor` and completion are new.
