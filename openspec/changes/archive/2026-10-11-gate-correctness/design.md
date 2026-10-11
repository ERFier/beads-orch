# Design

## Context

- **Gate command.** `gitops.test_cmd(i, db)` returns the first `TEST:` line of the ticket description, else the repo's `test_command`. `gitops.run_gate` runs it as `sh(["bash", "-lc", cmd], cwd=<worktree>, timeout=general.timeout_s, group=True)`. `kinds.process_work` calls it after a work run unless the role has `run_tests = false`; `gitops.do_merge` calls the same function after merging the base branch into the ticket branch, so the merge gate also runs the `TEST:` line.
- **Classification.** `failures.classify_gate` returns `env` for exit 126/127 or when the first non-empty output line matches an anchored `bash: …: No such file or directory|command not found|Permission denied` pattern, else `code` (REQ-6: decide from exit status and the first line only, never scan the whole output). `env` holds the ticket with `needs-human` and no attempt; at merge it keeps `ready-to-merge` (living spec `environment-failures`).
- **Preflight.** `preflight.check` (start of `orch run`) and `preflight.shell_check` (`orch approve`) resolve `bash` via PATH and probe it with `[bash, "-lc", "test -f .orch-preflight"]` in a temp directory.
- **Prompts.** `agents.repos_overview` renders each repo as `gate \`<test_command>\``. `planner.md` asks for `TEST: <the repo's gate command, e.g. pre-commit run --all-files && pytest>`; `replanner.md` reuses the planner's format. This repo's role note `docs/agents/architect.md` tells planners to copy `test_command` verbatim, including venv activation and `PYTHONPATH`.
- **Tests.** `tests/conftest.py` `Workspace.orch` and several `tests/test_*.py` start `[sys.executable, "-m", "beads_orch", …]` with the temp workspace as working directory and the inherited environment. Agents get a scrubbed environment without `PYTHONPATH`; the `orch-agent` wrapper pins the dispatcher's own import directory (ADR-0009), so it follows whatever the orch subprocess imported.
- **Running dispatcher.** This workspace's orch runs from a release tag and ignores unknown `orch.toml` keys.

## Goals / Non-Goals

**Goals:**
- One place for gate environment setup per repo, used by every gate command.
- The merge gate always checks the full suite when the repo defines one.
- The test suite cannot silently test another checkout.
- The gate shell can be named without changing PATH.

**Non-Goals:**
- A separate fast gate per attempt, skipping the merge gate on an unchanged tree, or dropping the reviewer's own gate run (`beads-orch-1zt`).
- Rerunning failed tests (`beads-orch-gz4`).
- Running the gate outside orch's environment or in a container (`beads-orch-yjj`).
- Supporting non-POSIX gate shells together with `gate_setup` (see Decision 3).

## Decisions

### 1. Setup and command are composed into one shell script

With `gate_setup` set, orch passes the gate shell one script:

```
{ <gate_setup>
} || { s=$?; printf setup > "$ORCH_GATE_STATUS"; exit "$s"; }
<command>
```

- **Same process:** a `{ …; }` group runs in the current shell, so `source`/`.` activation and `export` reach the command. A subshell `( … )` or a separate process would lose them.
- **Newlines, not `&&`:** the setup and the command are inserted on their own lines, so `;`, `||` or a trailing comment in either cannot change how the other is grouped.
- **Without `gate_setup`** orch passes the command unchanged, so existing workspaces see byte-identical gate invocations.
- **Alternative rejected: two separate shell runs.** Activation would not carry over, which is the whole point of the key.
- **Alternative rejected: prepending `gate_setup && ` as text.** Operator precedence with a command containing `||` or `;` would differ from what the operator wrote.

### 2. A setup failure is recognised through a status file, not output

orch creates an empty temp file outside the worktree, passes its path as `ORCH_GATE_STATUS` to the gate process, and reads it after the run. Content `setup` means the setup failed; `classify_gate` then returns `env` regardless of the exit status, with the cause "gate setup failed (exit N)". The file is removed afterwards.

- **Why not a reserved exit code:** any exit code can also come from a test runner or a script.
- **Why not a marker line in the output:** the setup's own output comes first, and REQ-6 forbids scanning the whole output.
- **Trust:** the command (a `TEST:` line) could write the same file. The only effect is an `env` hold with `needs-human` instead of a counted attempt, which a human sees; the `TEST:` line is already an accepted arbitrary command.

### 3. `gate_shell` is an argument list with the script appended

`[general] gate_shell` (default `["bash", "-lc"]`) is validated at config load and on reload: a non-empty list of non-empty strings, else a config error naming the key. orch runs `[*gate_shell, script]` with `cwd=<worktree>`, still through `util.sh` without `shell=True`.

- Decision 1's script uses POSIX `{ }` grouping, so `gate_setup` requires a POSIX-compatible shell (bash, dash, sh, zsh). This is documented next to the key; no check tries to detect the shell family.
- `classify_gate` keeps its exit-status rules (126/127 are POSIX shell conventions) and its anchored first-line rule. The `bash:` prefix pattern is widened to match the basename of the configured shell program, still anchored.
- Preflight resolves `gate_shell[0]` (by PATH when it has no directory part, otherwise as a path) and probes `[*gate_shell, "test -f .orch-preflight"]`. Its log line names the resolved program.

### 4. Merge gate selection

`run_gate` gets a `merge` flag. With `merge=True` the command is the repo's `test_command`; only when that is empty does it fall back to the ticket's `TEST:` line. `gate_setup` applies in both cases. `do_merge` passes `merge=True`; `process_work` passes nothing.

- This makes narrowed `TEST:` lines safe to write, which the planner prompt now asks for.
- **Cost:** a ticket whose `TEST:` line was narrower than the full suite now runs the full suite once more at merge. Removing redundant full runs is `beads-orch-1zt`.

### 5. The test suite pins `PYTHONPATH` once, at conftest import

`tests/conftest.py` computes `SRC = Path(__file__).resolve().parents[1] / "src"` and, at import, sets `os.environ["PYTHONPATH"]` to `SRC` followed by any existing entries made absolute against the current directory. Every subprocess the suite starts inherits it.

- `PYTHONPATH` entries precede site-packages and the editable install's `.pth` path, and a meta-path editable finder is consulted after the path finder, so the checkout wins in both install styles.
- Setting it once at import covers `Workspace.orch`, the direct `subprocess.run([sys.executable, "-m", "beads_orch", …])` calls in other test modules, and the fakes. A per-call `env=` would have to be repeated in each of them.
- A guard test runs `python -c "import beads_orch; print(beads_orch.__file__)"` from a temp directory with the inherited environment and asserts the path is under `SRC`.
- Agent runs still get no `PYTHONPATH` (agent-hardening scrub); `orch-agent` keeps pinning the dispatcher's import directory, which is now `SRC`.

### 6. Prompts and the repo overview

- `repos_overview` renders `setup \`<gate_setup>\`` (omitted when empty) and `gate \`<test_command>\``.
- `planner.md`'s ticket format becomes `TEST: <tests to run for this ticket, e.g. pytest tests/test_x.py; the repo's gate setup runs first>`, with rules: no commands copied from project documents; documents-only tickets have no `TEST:` line (they then get `test_command` as their attempt gate when their role runs tests). `replanner.md` refers to the same rule.
- The role identification lines (first lines) do not change, so the fake agent keeps recognising roles; the fake planner's `TEST: true` lines stay valid.

### 7. ADR-0011

Records Decisions 1–4, amends the security model's sentence "the gate runs via `bash -lc`" to "via the configured gate shell (default `bash -lc`)", and lists the migration. `AGENTS.md`'s non-negotiable "The gate runs via `bash -lc <command>` on purpose and nowhere else" becomes "The gate runs via the configured gate shell (`[general] gate_shell`, default `bash -lc`) on purpose and nowhere else."

## Risks / Trade-offs

- [`gate_setup` calls `exit 0`] → the shell ends before the command runs and the gate passes. → Documented next to the key; a flow test pins that a failing setup fails. A pre-check of the setup text is not attempted (it is trusted operator config).
- [A workspace adds `gate_setup` to `orch.toml` before upgrading orch] → the old orch ignores the key; if `test_command` was shortened at the same time, the gate runs without activation and fails as an `env` hold. → Migration order in the changelog and ADR: upgrade orch first, then move the setup.
- [Merge gate now runs the full suite for narrowed tickets] → longer merges. → Accepted; `beads-orch-1zt` reduces full runs later.
- [Setup runs twice for old `TEST:` lines that still contain activation] → harmless, slightly slower until the tickets are done.
- [A non-POSIX `gate_shell` with `gate_setup`] → syntax error in the shell, classified as `code` or `env` depending on its message. → Documented requirement; preflight logs the configured shell.

## Migration Plan

1. Release orch with this change and reinstall it.
2. Per workspace, optionally move environment setup from `test_command` into `gate_setup`. For this repo: `gate_setup = '. ~/.venvs/beads-orch-gate/bin/activate && export PYTHONPATH="$PWD/src"'`, `test_command = 'ruff check . && ruff format --check . && python -m pytest -q'`.
3. Shorten the role note in `docs/agents/architect.md`: `TEST:` lines select tests; setup and `PYTHONPATH` come from `gate_setup`.
4. Rollback: remove `gate_setup`/`gate_shell` and restore the old `test_command`; older orch versions ignore the keys.
