# Design

## Context

- **Attempt gate command.** `gitops.test_cmd(i, db, merge=False)` returns the ticket's `TEST:` line first, then `attempt_test_command`, then `test_command`. The merge gate takes `integration_test_command` or `test_command`, and the `TEST:` line only as a last fallback (ADR-0011 Decision 4, ADR-0013, ADR-0028).
- **Gate script.** `gate_script(setup, command)` builds the script for the gate shell (ADR-0011 Decision 1):
  ```
  { <setup>
  } || { s=$?; printf setup > "$ORCH_GATE_STATUS"; exit "$s"; }
  <command>
  ```
  `_gate_once` creates the temp status file only when `gate_setup` is set. `_setup_failed` reads exactly `setup` from it, and the failure is then reported as `env` with the text `gate setup failed (exit N)`.
- **Failure and rerun.** `_execute_gate` runs the command once. On a code failure with `gate_rerun` set, it runs `gate_rerun` once more (ADR-0013 Decision 3). `_failed(cmd, out, tail)` writes `Acceptance gate failed (<cmd>). Failing tests: …. Reproduce with: <cmd>.` followed by the tail. `classify_gate` decides between `env` and `code`, and exit 127 counts as `env`.
- **Records.** `run_gate` journals one gate line per run with the command (ADR-0022). It stores `last_gate.command` for `$GATE_RESULT` (ADR-0013 Decision 5). It fingerprints `[*gate_shell, setup, command]` for reuse (REQ-46).
- **Config.** `_check_gate_keys` rejects non-string values of `gate_setup`, `attempt_test_command`, `integration_test_command` and `gate_rerun`. Unknown keys directly in `[repos.<db>]` are not rejected, so an older orch ignores a new key. `doctor._GATE_FIELDS` lists the commands that `orch doctor --gate` probes.
- **This repo.** `orch.toml` runs ruff at the start of `test_command`, `integration_test_command`, `attempt_test_command` and `gate_rerun`. `tests/unit/test_gate_commands.py` pins the pytest parts of those commands. The gate venv `~/.venvs/beads-orch-gate` has ruff and no type checker. `pyproject.toml` has no type-checker configuration, and `.gitignore` has no entry for a type-checker cache.
- **Project rules.**
  - ADR-0004/ADR-0035: no runtime dependency, and dev tools go in the `dev` extra with upper bounds.
  - AGENTS.md: non-Python dev tools are allowed only for test fakes.
  - The bundled prompts are repo-neutral. They name no linter, and the fake agent recognises a prompt by its first line.

## Goals / Non-Goals

**Goals:**
- Static checks that a repo declares run at every attempt gate, also when the ticket has a `TEST:` line, and a failure names them.
- beads-orch is type-checked in its gates by a pinned checker that is a dev tool only, with a baseline that can only shrink.
- Without the new key, every gate runs exactly as today.

**Non-Goals:**
- Changing the merge, release or rerun gate commands.
- Type-checking `tests/`, or strict mode for whole existing modules.
- Changing the bundled prompts or the fake agent.

## Decisions

### 1. One optional key, `[repos.<db>] attempt_check_command`, for every attempt gate

The new optional string key holds the repo's fast static checks. When it is a non-empty string, it runs before **every** attempt gate command: the `TEST:` line, `attempt_test_command`, or the fallback `test_command`. The merge gate, the release gate and `gate_rerun` stay unchanged. A missing or empty key gives today's command. A non-string value is a `ConfigError` naming the repo and the key, checked in `_check_gate_keys`. `orch doctor --gate` probes the key: it is added to `_GATE_FIELDS` after `attempt_test_command`.

The name follows `attempt_test_command`: the key belongs to the attempt stage, and the merge gate does not use it.

Rejected:
- Running the check only before a `TEST:` line. Then the check and an `attempt_test_command` without its own checks would be two places to keep in sync. With the key, this repo's `attempt_test_command` loses its ruff prefix (Workflow follow-up).
- A `[gate]` table. Every gate key is per repo today.
- Also prefixing the merge gate. Its `test_command` is the full gate the repo defines, checks included.

### 2. The check runs in the same shell process, as a second guarded block

`gate_script(setup, command, check="")` composes the script as follows:

```
{ <setup>
} || { s=$?; printf setup > "$ORCH_GATE_STATUS"; exit "$s"; }
{ <check>
} || { s=$?; printf check > "$ORCH_GATE_STATUS"; exit "$s"; }
<command>
```

The setup block is left out when `gate_setup` is empty, and the check block when the check is empty. Without a check, the script is byte for byte today's. `_gate_once` creates the status file when the setup or the check is set. A status of exactly `check` means the check failed. `setup` keeps its meaning. One process means that environment changes made by `gate_setup` (an activated venv) apply to the check, and the run is journaled as one gate line.

Rejected:
- Joining the check and the command as `<check> && <command>` without a status. orch could not tell which part failed.
- A separate gate run for the check. That is a second process and a second journal line for one stage, and `gate_setup` would run twice.

### 3. One command text: `<check> && <command>`

With a check, `test_cmd(..., merge=False)` returns `<check> && <command>`. orch uses that text in five places: the log, the journal's `command`, `last_gate.command` (so reviewers see it in `$GATE_RESULT`), the reuse fingerprint and the failure text. The script body comes from the two parts (Decision 2), not from this text. Because the fingerprint covers the check, changing the check runs the next gate again. Attempt records written before this change keep matching as long as no check is set.

Rejected:
- A new journal field for the check. That would change the journal contract for no reader.

### 4. A failing check is named and not rerun

When the status reads `check` and `classify_gate` returns `code`, the reason is:

```
Attempt check failed (<check>). Reproduce with: <check>.
<tail of the output, 2500 chars>
```

The gate counts as a failed attempt gate, exactly like a failed `TEST:` line. `gate_rerun` is not run. A static check gives the same result on the same tree, and this repo's `gate_rerun` runs the same checks again. When `classify_gate` returns `env` (for example, exit 127 because `mypy` is missing from the gate venv), the failure is an environment failure as today, and the ticket is held without counting an attempt. The output tail names the missing program.

Rejected:
- Rerunning the check. That costs time and never changes the result.
- Reporting the check as `env`. Its findings are code defects the agent must fix.

### 5. The type checker is mypy, in the dev extra

`dev` gains `mypy>=1.13,<2`. The lower bound is the version the gate venv receives (task 3.1). If that version is older, the implementer lowers the bound to it and records the version in the ADR. `dependencies = []` stays, and no module of `src/beads_orch` imports mypy.

Of the two candidates the ticket names, pyright is ruled out by a project rule, not by speed. pyright runs on Node.js. The PyPI package `pyright` is a wrapper that downloads Node.js and the npm package on its first run. That is a network request at gate time, outside the pinned dev extra. AGENTS.md allows non-Python dev tools only for test fakes. mypy is a Python package, installs with the dev extra, runs offline, and is known to coding agents.

Speed was not measured, because neither checker is installed. Task 3.3 measures mypy cold and warm and records the numbers in ADR-0040.

Rejected:
- pyright, for the reason above.
- Both checkers. Two baselines and two sets of findings.

### 6. Configuration: whole package, Python 3.11, typed new code, a baseline that only shrinks

`[tool.mypy]` in `pyproject.toml` sets:
- `files = ["src/beads_orch"]`;
- `python_version = "3.11"`;
- `check_untyped_defs = true`;
- `disallow_untyped_defs = true`;
- `disallow_incomplete_defs = true`;
- `warn_unused_ignores = true`;
- `warn_redundant_casts = true`.

The baseline consists of two `[[tool.mypy.overrides]]` tables:
- **untyped baseline:** the modules that existed at the baseline run and still have unannotated definitions. For them, `disallow_untyped_defs = false` and `disallow_incomplete_defs = false`.
- **error baseline:** the modules whose remaining findings are not fixed in this change. For them, `ignore_errors = true`.

A module that is not on a list is checked fully, so a new or split module needs typed definitions. A new unit test, `tests/unit/test_type_check_config.py`, holds both lists as frozen sets taken at the baseline run. It asserts:
- each list in `pyproject.toml` is a subset of its frozen set;
- each entry names an existing module under `src/beads_orch`.

Removing a module from a list passes the test. Adding one fails it. The frozen sets are edited only to remove entries, and reviewers reject growth. Inline `# type: ignore[code]` comments with an error code are allowed for single lines. A bare `# type: ignore` is not allowed. `warn_unused_ignores` removes stale ones. `tests/` stays unchecked.

Rejected:
- A mypy baseline file from a third-party tool. That would be a new dev dependency.
- A per-module allowlist in the gate command. That is invisible to `mypy` run by hand.
- `strict = true` globally. Its other flags, such as `warn_return_any` and `disallow_any_generics`, need a larger first pass than the ticket's basic start. Tightening per module is left to later tickets.

### 7. Real defects are fixed, findings are not hidden

In the baseline task, the implementer runs mypy once and sorts each finding:
- **A real defect** (a wrong attribute, a possible `None` used without a check, a wrong arity or a wrong return): fixed in the same task. Each fix gets a unit test when a test can show the defect. A defect too large for the task is filed as `orch backlog` and its module goes on the error baseline.
- **An annotation gap:** fixed by an annotation, or the module goes on a baseline list.

No fix changes behaviour that a requirement describes.

### 8. The cache stays out of the tree

`.mypy_cache/` goes into `.gitignore`. `gate_tree` uses `git add -A` on a temporary index. Without the entry, the cache would enter the gate tree, so the tree would change on every run and gate reuse (REQ-46) would never match. Agents could also commit the cache. The cache stays inside each worktree. A fresh worktree runs mypy cold, and task 3.3 measures that case.

Rejected:
- A shared cache directory outside the worktrees. Concurrent gates in several worktrees would write the same cache.

### 9. Docs name mypy where they name ruff; bundled prompts stay as they are

AGENTS.md (must-do 2 and the quick reference), `docs/agents/implementer.md`, `CONTRIBUTING.md` and `docs/development.md` change `ruff check . && ruff format --check .` to `ruff check . && ruff format --check . && mypy`. This text is not shown to agents of other repos.

The bundled `worker.md` and `tester.md` name no linter today, so they stay unchanged. The attempt check enforces the checks whatever the prompt says, and its failure text tells the agent what to run.

Rejected:
- Naming mypy in the bundled prompts. They serve every repo.
- A new placeholder for the check command. That is a new prompt contract, and the failure text already carries the command.

### 10. This repo's gate commands change after the release

orch reads `orch.toml` from the live checkout. If commands with `mypy` were merged before mypy is in the gate venv, every gate would fail as `env`. So the edits to this repo's `orch.toml` and to `tests/unit/test_gate_commands.py` are a Workflow follow-up, applied after mypy is installed in the gate venv (by the human, before planning) and after the release:
- `attempt_check_command = 'ruff check . && ruff format --check . && mypy'`;
- `attempt_test_command` without its ruff prefix;
- `test_command`, `integration_test_command` and `gate_rerun` with `&& mypy` after the ruff part.

Rejected:
- Changing `orch.toml` in a task of this change. An older orch would then run `attempt_test_command` without ruff until the restart, and the merge of the change into `develop` would depend on the install.

## Invariants

This change does not touch "no push", "branch moves only through `merge_into`", or "hooks never stop the loop". The new key comes from `orch.toml` (trusted config) and runs in the configured gate shell, like `gate_setup`. The `TEST:` line stays the only command taken from a ticket. The check never comes from ticket text, a result file or agent output. `ORCH_GATE_STATUS` keeps its location outside the worktree and gains the one value `check`.

## Risks / Trade-offs

- **A cold mypy run in every new worktree adds time to the first attempt gate.** Task 3.3 measures it. If the cold run is slower than the attempt gate the check precedes, the follow-up keeps mypy out of `attempt_check_command` and in the merge gate only, and files a backlog ticket for a faster setup.
- **Baseline lists invite growth.** The frozen sets in the unit test make growth visible in the diff and fail the test until the set is edited. The review rule in `docs/agents/reviewer.md` names it.
- **Repos that set the key and also start `test_command` with the same checks run them twice at an attempt without `attempt_test_command`.** The docs say to drop the checks from `attempt_test_command` once the key is set. Running them twice costs only the checks' run time.

## Migration

Nothing to migrate. Without `attempt_check_command`, every gate script, command text, journal line and fingerprint stays byte for byte as today. Older orch versions ignore the key.
