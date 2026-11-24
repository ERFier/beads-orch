# ADR-0040: Attempt checks before every attempt gate, and mypy as a dev-only type checker

Status: Accepted · Date: 2026-10-25 · Builds on ADR-0004 and ADR-0035 (stdlib-only runtime package, dev tools in the `dev` extra with upper bounds), ADR-0011 (gate script, `gate_setup`, `ORCH_GATE_STATUS`), ADR-0013 (gate rerun, Decision 3; gate reuse), ADR-0022 (run journal), ADR-0028 (gate scope) · Amends ADR-0011 (one new `ORCH_GATE_STATUS` value) and the rerun requirement REQ-49

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0181](0181-gate-command-only-from-metadata.md) (D1).

## Context

This change takes two candidates (`openspec/changes/type-check/proposal.md`):

- **`beads-orch-8kvs`: agents skip ruff, and each miss costs a round.** On 2026-10-23 `codex-luna` skipped ruff five times in one day. The attempt gate runs the ticket's `TEST:` line when it has one, so the ruff prefix of this repo's `attempt_test_command` does not run there, and the miss shows up only at the merge gate or in review.
- **`beads-orch-0ho0`: the code base has no type checker.** `src/beads_orch` has 17,867 lines (2026-10-25). After a language review on 2026-10-23 the user decided that orch stays in Python and that a static type checker is the cheap answer to its growth. No gate finds a wrong type, a missing attribute or a wrong arity before a test runs the line. The planned module split (`beads-orch-92at`) will move many names.

**The code today** (develop at 9c1e068):

- `gitops.test_cmd(i, db, merge=False)` returns the ticket's `TEST:` line, then `attempt_test_command`, then `test_command`. The merge gate takes `integration_test_command` or `test_command`, and the `TEST:` line only as a last fallback (ADR-0011 Decision 4, ADR-0013, ADR-0028).
- `gate_script(setup, command)` builds `{ <setup>\n} || { s=$?; printf setup > "$ORCH_GATE_STATUS"; exit "$s"; }\n<command>` (ADR-0011 Decision 1). `_gate_once` creates the status file only when `gate_setup` is set; `_setup_failed` reads exactly `setup` and reports `env` with `gate setup failed (exit N)`.
- `_execute_gate` runs the command once and, on a `code` failure with `gate_rerun` set, runs `gate_rerun` once more (ADR-0013 Decision 3, REQ-49). `_failed(cmd, out, tail)` writes `Acceptance gate failed (<cmd>). Failing tests: …. Reproduce with: <cmd>.` and the tail. `classify_gate` decides `env` or `code`; exit 127 is `env`.
- `run_gate` journals one gate line with the command (ADR-0022), stores `last_gate.command` for `$GATE_RESULT` (ADR-0013 Decision 5) and fingerprints `[*gate_shell, setup, command]` for reuse (REQ-46).
- `config._check_gate_keys` rejects non-string `gate_setup`, `attempt_test_command`, `integration_test_command` and `gate_rerun`. Unknown keys in `[repos.<db>]` are not rejected, so an older orch ignores a new key. `doctor._GATE_FIELDS` lists the commands `orch doctor --gate` probes.
- This repo's `orch.toml` starts `test_command`, `integration_test_command`, `attempt_test_command` and `gate_rerun` with ruff; `tests/unit/test_gate_commands.py` pins their pytest parts. `pyproject.toml` has no type-checker configuration and `.gitignore` no type-checker cache entry.

This ADR records Decisions 1–10 of `openspec/changes/type-check/design.md`, their rejected alternatives, the invariants, the risks and the migration.

### Requirement numbers

The next free number in `docs/` was REQ-236 (highest: REQ-235, ADR-0039; integration-conflicts holds REQ-220..REQ-233 and ADR-0038). In spec order:

| REQ | Requirement | Spec |
|---|---|---|
| **REQ-236** | Attempt checks run before every attempt gate command | `specs/acceptance-gate` (ADDED) |
| **REQ-237** | A failing attempt check is named | `specs/acceptance-gate` (ADDED) |
| **REQ-238** | `attempt_check_command` is validated and probed | `specs/acceptance-gate` (ADDED) |
| **REQ-239** | The type checker is a dev tool only | `specs/type-check` (ADDED) |
| **REQ-240** | The type checker covers the package for Python 3.11 | `specs/type-check` (ADDED) |
| **REQ-241** | The type-check baseline only shrinks | `specs/type-check` (ADDED) |
| **REQ-242** | The type-checker cache stays out of gate trees | `specs/type-check` (ADDED) |
| **REQ-49** (amended) | A failed gate is rerun once when the repo allows it: failing attempt checks are not rerun | `specs/acceptance-gate` (MODIFIED) |

None of these numbers was taken on develop at 9c1e068. The tests use the names `test_req<n>_…`.

**Contract changes:**

- One optional `orch.toml` key, `[repos.<db>] attempt_check_command` (string).
- One new value, `check`, of the gate status file `ORCH_GATE_STATUS` (ADR-0011), and the variable is now also set when only the check is set.
- No result-file field, state field, journal field, hook event, kind, label, prompt placeholder, CLI command or runtime dependency. The bundled prompts and `tests/fakes/agent` are unchanged (design "Non-Goals").
- Not BREAKING for `orch.toml` or result files; older orch versions ignore the key.

## Decision

### 1. One optional key, `[repos.<db>] attempt_check_command`, for every attempt gate (REQ-236, REQ-238)

The key holds a repo's fast static checks. When it is a non-empty string, it runs before **every** attempt gate command: the `TEST:` line, `attempt_test_command` or the fallback `test_command`. The merge gate, the release gate and `gate_rerun` are unchanged. A missing or empty key gives today's command. A non-string value is a `ConfigError` naming the repo and the key, checked in `_check_gate_keys`. `orch doctor --gate` probes it: the key joins `_GATE_FIELDS` after `attempt_test_command`. The name follows `attempt_test_command`: it belongs to the attempt stage.

*Rejected:*

- Running the check only before a `TEST:` line. The check and an `attempt_test_command` without its own checks would be two places to keep in sync. With the key, this repo's `attempt_test_command` loses its ruff prefix (Decision 10).
- A `[gate]` table. Every gate key is per repo today.
- Also prefixing the merge gate. Its `test_command` is the full gate the repo defines, checks included.

### 2. The check runs in the same shell process, as a second guarded block (REQ-236)

`gate_script(setup, command, check="")` composes:

```
{ <setup>
} || { s=$?; printf setup > "$ORCH_GATE_STATUS"; exit "$s"; }
{ <check>
} || { s=$?; printf check > "$ORCH_GATE_STATUS"; exit "$s"; }
<command>
```

The setup block is left out when `gate_setup` is empty, the check block when the check is empty. Without a check the script is byte for byte today's. `_gate_once` creates the status file when the setup **or** the check is set. A status of exactly `check` means the check failed; `setup` keeps its meaning. One process means that environment changes made by `gate_setup` (an activated venv) apply to the check, and the run is journaled as one gate line.

*Rejected:*

- Joining check and command as `<check> && <command>` in the script without a status. orch could not tell which part failed.
- A separate gate run for the check: a second process and journal line for one stage, and `gate_setup` would run twice.

### 3. One command text: `<check> && <command>` (REQ-236)

With a check, `test_cmd(..., merge=False)` returns `<check> && <command>`. orch uses that text in five places: the log, the journal's `command`, `last_gate.command` (so reviewers see it in `$GATE_RESULT`), the reuse fingerprint and the failure text. The script body is built from the two parts (Decision 2), not from this text. Because the fingerprint covers the check, a changed check runs the next gate again. Attempt records written before this change keep matching as long as no check is set.

*Rejected:* a new journal field for the check. It changes the journal contract for no reader.

### 4. A failing check is named and not rerun (REQ-237, amended REQ-49)

When the status reads `check` and `classify_gate` returns `code`, the reason is:

```
Attempt check failed (<check>). Reproduce with: <check>.
<tail of the output, 2500 chars>
```

It counts as a failed attempt gate, exactly like a failed `TEST:` line. `gate_rerun` is **not** run: a static check gives the same result on the same tree, and this repo's `gate_rerun` runs the same checks again. When `classify_gate` returns `env` (for example exit 127 because `mypy` is missing from the gate venv), it is an environment failure as today, and the ticket is held without counting an attempt; the output tail names the missing program. An attempt command that fails after a passing check is rerun as before.

REQ-49 gains "failing attempt checks" in its list of failures that are not rerun (with environment failures, setup failures and timeouts).

*Rejected:*

- Rerunning the check. It costs time and never changes the result.
- Reporting the check as `env`. Its findings are code defects the agent must fix.

### 5. The type checker is mypy, in the dev extra, pinned `mypy>=2.4,<3` (REQ-239)

`dev` gains `mypy>=2.4,<3`. `dependencies = []` stays, and no module of `src/beads_orch` imports mypy.

**The pin.** design.md writes `mypy>=1.13,<2` and adds the rule "The lower bound is the version the gate venv receives". Checked while planning (2026-10-25): `~/.venvs/beads-orch-gate` itself has no mypy; inside the activated gate venv `command -v mypy` gives `/usr/local/py-utils/bin/mypy`, version **2.4.0**. That is outside `<2`. By Decision 5's own rule the lower bound is the version the gate runs (2.4) and the upper bound the next major (3), so `mypy>=2.4,<3` replaces design.md's `>=1.13,<2`. mypy 2.4 accepts `python_version = "3.11"`: `mypy --python-version 3.11 --check-untyped-defs src/beads_orch` ran in the planning trial and again for this ADR (144 findings in 17 files, 28 source files checked). If the human installs the dev extra into the gate venv (tasks.md "Before planning"), it resolves to a 2.x release that satisfies the same pin.

**pyright is ruled out by a project rule, not by speed.** pyright runs on Node.js. The PyPI package `pyright` is a wrapper that downloads Node.js and the npm package on its first run: a network request at gate time, outside the pinned dev extra. AGENTS.md allows non-Python dev tools only for test fakes (pinned in their own manifest). mypy is a Python package, installs with the dev extra, runs offline and is known to coding agents.

*Rejected:*

- pyright, for the reason above.
- Both checkers: two baselines and two sets of findings.

### 6. Configuration: whole package, Python 3.11, typed new code, a baseline that only shrinks (REQ-240, REQ-241)

`[tool.mypy]` in `pyproject.toml`:

```toml
[tool.mypy]
files = ["src/beads_orch"]
python_version = "3.11"
check_untyped_defs = true
disallow_untyped_defs = true
disallow_incomplete_defs = true
warn_unused_ignores = true
warn_redundant_casts = true
```

The baseline is two `[[tool.mypy.overrides]]` tables:

- **untyped baseline:** the modules that existed at the baseline run and still have unannotated definitions; `disallow_untyped_defs = false`, `disallow_incomplete_defs = false`.
- **error baseline:** the modules whose remaining findings are not fixed in this change; `ignore_errors = true`.

A module on no list is checked fully, so a new or split module needs typed definitions. The new unit test `tests/unit/test_type_check_config.py` holds both lists as **frozen sets** taken at the baseline run and asserts that each list in `pyproject.toml` is a subset of its frozen set and that each entry names an existing module under `src/beads_orch`. Removing a module from a list passes; adding one fails, naming the module; a stale entry fails, naming it. The frozen sets are edited only to remove entries, and reviewers reject growth. Inline `# type: ignore[code]` with an error code is allowed for single lines; a bare `# type: ignore` is not (REQ-240). `warn_unused_ignores` removes stale ones. `tests/` stays unchecked.

*Rejected:*

- A mypy baseline file from a third-party tool: a new dev dependency.
- A per-module allowlist in the gate command: invisible to `mypy` run by hand.
- `strict = true` globally. Its other flags (`warn_return_any`, `disallow_any_generics`, …) need a larger first pass; tightening per module is left to later tickets.

### 7. Real defects are fixed, findings are not hidden

In the baseline task the implementer runs mypy once and sorts each finding:

- **A real defect** (wrong attribute, possible `None` used without a check, wrong arity, wrong return): fixed in the same task, with a unit test when a test can show it. A defect too large for the task is filed with `orch backlog` and its module goes on the error baseline.
- **An annotation gap:** fixed by an annotation, or the module goes on a baseline list.

No fix changes behaviour that a requirement describes.

### 8. The cache stays out of the tree (REQ-242)

`.mypy_cache/` goes into `.gitignore`. `gate_tree` uses `git add -A` on a temporary index; without the entry the cache would enter the gate tree, the tree id would change on every run, gate reuse (REQ-46) would never match, and agents could commit the cache. The cache stays inside each worktree; a fresh worktree runs mypy cold (measured in task 3.3).

*Rejected:* a shared cache directory outside the worktrees. Concurrent gates in several worktrees would write the same cache.

### 9. Docs name mypy where they name ruff; bundled prompts stay as they are

AGENTS.md (must-do 2 and the quick reference), `docs/agents/implementer.md`, `CONTRIBUTING.md` and `docs/development.md` change `ruff check . && ruff format --check .` to `ruff check . && ruff format --check . && mypy`. This text is not shown to agents of other repos. The bundled `worker.md` and `tester.md` name no linter and stay unchanged; the attempt check enforces the checks whatever the prompt says, and its failure text tells the agent what to run. `tests/fakes/agent` is unchanged because the prompts' first lines and spec headings are unchanged.

*Rejected:*

- Naming mypy in the bundled prompts. They serve every repo.
- A new placeholder for the check command: a new prompt contract, and the failure text already carries the command.

### 10. This repo's gate commands change after the release (Workflow follow-up)

orch reads `orch.toml` from the live checkout. Commands with `mypy` merged before mypy is in the gate venv would make every gate fail as `env`. So the edits to this repo's `orch.toml` and `tests/unit/test_gate_commands.py` are a post-release Workflow follow-up, applied after mypy is installed in the gate venv (by the human, before planning) and after the release that ships the key:

- `attempt_check_command = 'ruff check . && ruff format --check . && mypy'`;
- `attempt_test_command` without its ruff prefix;
- `test_command`, `integration_test_command` and `gate_rerun` with `&& mypy` after the ruff part.

*Rejected:* changing `orch.toml` in a task of this change. An older orch would run `attempt_test_command` without ruff until the restart, and the merge of the change into `develop` would depend on the install.

### Non-goals

- Changing the merge, release or rerun gate commands.
- Type-checking `tests/`, or strict mode for whole existing modules.
- Changing the bundled prompts or the fake agent.

## Invariants touched

- No push, branch moves only through `merge_into`, hooks never stop the loop: not touched.
- `attempt_check_command` comes from `orch.toml` (trusted config) and runs in the configured gate shell, like `gate_setup`. The `TEST:` line stays the only command taken from a ticket. The check never comes from ticket text, a result file or agent output.
- `ORCH_GATE_STATUS` keeps its location outside the worktree (a fresh `mkstemp` file per run) and gains the one value `check`.
- No `shell=True`: the gate argv stays `[*gate_shell, gate_script(setup, command, check)]`.
- The installed package stays standard library only (ADR-0004, ADR-0035); mypy is a dev tool.

## Consequences and risks

- **A cold mypy run in every new worktree adds time to the first attempt gate.** Task 3.3 measures it. If the cold run is slower than the attempt gate the check precedes, the follow-up keeps mypy out of `attempt_check_command` and in the merge gate only, and files a backlog ticket for a faster setup.
- **Baseline lists invite growth.** The frozen sets in `tests/unit/test_type_check_config.py` make growth visible in the diff and fail until the set is edited; `docs/agents/reviewer.md` names the review rule.
- **Double checks.** A repo that sets the key and also starts `test_command` with the same checks runs them twice at an attempt without `attempt_test_command`. The docs say to drop the checks from `attempt_test_command` once the key is set; running them twice costs only the checks' run time.
- **Missing checker.** Until mypy is in the gate venv, a check naming `mypy` fails every attempt gate as `env` (exit 127). Decision 10 orders the follow-up so this does not happen in this repo.
- **mypy major releases.** `<3` keeps a new major out until someone raises the pin deliberately; a 2.x minor may add findings, which the attempt check then reports as code failures.
- **Security.** The check is trusted config run like `gate_setup`; a failing check is not rerun, so the rerun path (GE13–GE15) has one case fewer. The threat-model rows for REQ-236..REQ-242 and the REQ-49 wording are written by the dependent security ticket.

## Implementation guidance

Work packages map to `openspec/changes/type-check/tasks.md`.

- **Config and doctor** (REQ-238, task 2.1): add `"attempt_check_command"` to the string keys of `config._check_gate_keys` and to `doctor._GATE_FIELDS` after `attempt_test_command`. Proved by the parametrized non-string case `("attempt_check_command", '["ruff"]')` in `tests/unit/test_config.py` (`test_req238_…`) and the doctor loops in `tests/integration/test_doctor_gate_live.py`.
- **Attempt gate** (REQ-236, REQ-237, amended REQ-49, task 2.2):
  - `gitops.attempt_check(db: str) -> str`: the key's value when it is a non-empty string, else `""`.
  - `test_cmd(i, db, merge=False) -> str` returns `f"{check} && {command}"` when a check is set and the command is non-empty; an empty command stays empty (no gate).
  - `gate_script(setup: str, command: str, check: str = "") -> str` composes Decision 2's script; with `check == ""` the output is byte for byte today's.
  - `_gate_once` creates the status file when setup or check is set. A new `_check_failed(path) -> bool` (or a generalised status reader) returns true for exactly `check`.
  - `_execute_gate`: on status `check` and `classify_gate == "code"`, the reason is `Attempt check failed (<check>). Reproduce with: <check>.` plus the 2500-char tail, no `gate_rerun`, the attempt is counted. On `env` the existing env path applies.
  - Journal, `last_gate.command` and fingerprint use the composed text from `test_cmd`.
  - Proved by integration tests that run the real gate shell through `run_gate` (no new e2e test, ADR-0020), one per scenario of REQ-236, REQ-237 and the two new REQ-49 scenarios. These tickets are `security-sensitive` (subprocess, gate).
- **mypy pin and config** (REQ-239, REQ-240, task 3.1): `mypy>=2.4,<3` in `[project.optional-dependencies] dev`; the `[tool.mypy]` table of Decision 6. Proved by unit tests that read `pyproject.toml`, search `src/beads_orch` for `import mypy` and bare `# type: ignore`, and run mypy on a temporary module `def f(x): return x`.
- **Baseline** (REQ-241, Decision 7, task 3.2): the two override tables and `tests/unit/test_type_check_config.py` with the frozen sets `UNTYPED_BASELINE: frozenset[str]` and `ERROR_BASELINE: frozenset[str]`.
- **Cache** (REQ-242): `.mypy_cache/` in `.gitignore`; a test that `gate_tree` returns the same tree id before and after creating `.mypy_cache/x` in a clean worktree.
- **Measurement** (task 3.3): cold and warm mypy run times, filled into "Measurements" below.
- **Docs** (Decision 9): `docs/extending.md` (the key, the `check` status value, "drop the checks from `attempt_test_command`"), the template `src/beads_orch/templates/orch.toml` (a commented `attempt_check_command`), `docs/architecture.md` (gate description), AGENTS.md, `docs/agents/implementer.md`, `docs/agents/reviewer.md` (baseline growth), `CONTRIBUTING.md`, `docs/development.md`. One `added` changelog fragment for the key.

## Measurements

Measured in task 3.3 on 2026-10-25 (`nproc`: 12; mypy 2.4.0, compiled). Each command ran three times; elapsed wall time is in seconds. Cold mypy runs clear `.mypy_cache` immediately before invoking `mypy`.

| Command | Median (s) | Three runs (s) |
|---|---:|---|
| `ruff check . && ruff format --check .` | 0.034 | 0.158, 0.031, 0.034 |
| `rm -rf .mypy_cache && mypy` (cold) | 1.507 | 1.507, 1.453, 1.548 |
| `mypy` (warm) | 0.123 | 0.113, 0.127, 0.123 |

The temporary probe produced both expected findings: `f` was reported as `no-untyped-def` (“Function is missing a type annotation”), and `g` as `return-value` (“Incompatible return value type (got "str", expected "int")”). The probe file was deleted after the run.

The attempt-gate median was **7.8 s** across **435** runs. Source: read-only `/workspaces/beads-orch/.orchestra/runs.jsonl`, records with `type == "gate"`, `stage == "attempt"`, `repo == "beads-orch"`, `duration_s` set, and `start` on or after 2026-10-18 (read 2026-10-25). The cold mypy median is below this median attempt gate.

*Planning trial (2026-10-25, not the task 3.3 measurement):* `mypy --python-version 3.11 --check-untyped-defs src/beads_orch` with mypy 2.4.0 from `/usr/local/py-utils/bin/mypy` ran without configuration: 144 findings, 2.8 s cold.

## Migration

Nothing to migrate. Without `attempt_check_command` every gate script, command text, journal line and fingerprint stays byte for byte as today. Older orch versions ignore the key. Workspaces that want the checks at every attempt set `attempt_check_command` after upgrading and drop the same checks from `attempt_test_command`. This repo does so in the post-release follow-up of Decision 10. Rollback: remove the key.
