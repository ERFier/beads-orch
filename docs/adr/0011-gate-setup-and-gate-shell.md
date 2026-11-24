# ADR-0011: Gate setup, merge gate selection and a configurable gate shell

Status: Accepted · Date: 2026-10-11 · Amends the security-model sentence on the gate shell (`docs/architecture.md`, `AGENTS.md`) · Builds on ADR-0006 (environment failures, preflight)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0013](0013-gate-stages-reuse-and-rerun.md) (D4): merge gate may be skipped when gate_ok matches tree and fingerprint; [ADR-0028](0028-gate-scope-and-test-debt.md) (D4): merges into integration branches use integration_test_command; [ADR-0040](0040-type-check.md) (D2): ORCH_GATE_STATUS also set for attempt_check_command, value check; [ADR-0042](0042-per-run-temp-dirs.md) (D2): status file in the gate's run dir, not the system temp dir (REQ-27 only); [ADR-0061](0061-path-gates.md) (D4): gate_rules may replace the base merge gate command by changed paths; [ADR-0082](0082-gate-command-field.md) (D4): ticket gate command from Beads metadata `test`, TEST: line legacy; [ADR-0181](0181-gate-command-only-from-metadata.md) (D2, D4).

## Context

The acceptance gate decides whether work is committed, reviewed and merged. Today (`src/beads_orch/gitops.py`):

- `test_cmd(i, db)` returns the first `TEST:` line of the ticket description, else the repo's `test_command`.
- `run_gate(db, i, path)` runs it as `sh(["bash", "-lc", cmd], cwd=path, check=False, timeout=general.timeout_s, group=True)`. `kinds.process_work` calls it after a work run (unless the role has `run_tests = false`), and `do_merge` calls the same function after merging the base branch into the ticket branch, so the merge gate also runs the `TEST:` line.
- `failures.classify_gate(returncode, output)` returns `env` for exit 126/127 or when the first non-empty output line matches the anchored `bash: …: No such file or directory|command not found|Permission denied` pattern, else `code` (REQ-6). `env` holds the ticket with `needs-human` and counts no attempt; at merge it keeps `ready-to-merge` (`hold_after_env_fault`).
- `preflight.check` (start of `orch run`) and `preflight.shell_check` (`orch approve`) resolve `bash` via PATH and probe `[bash, "-lc", "test -f .orch-preflight"]` in a temp directory.

Three problems follow (OpenSpec change `gate-correctness`, `proposal.md`):

1. **A `TEST:` line replaces the whole gate, including its environment setup.** Planners copied the short gate from `AGENTS.md` into every ticket of `native-fake-bd` (`beads-orch-7gh.*`) and `loop-safeguards` (`beads-orch-782.*`). Without the venv activation `ruff` was missing; without the absolute `PYTHONPATH` the merge gate imported the main checkout's code, so `782.5`, `.9`, `.10` and `.20` failed on their own missing changes after approved reviews, and earlier merges passed without testing their own code.
2. **The merge gate runs the ticket's `TEST:` line.** A narrowed line also narrows the last check before code reaches the base branch.
3. **The gate shell is whatever `bash` PATH finds.** On Windows that was Git Bash, MSYS2 or the WSL launcher, each with a different home and working-directory behaviour (`beads-orch-jwp`). There is no way to name the shell.

The security model (`docs/architecture.md`) and the `AGENTS.md` non-negotiable say the gate runs via `bash -lc` and nowhere else. Naming another shell changes that rule, so it needs a decision record. This ADR records design Decisions 1–4 and 7 of `openspec/changes/gate-correctness/design.md`. Decisions 5 (test-suite `PYTHONPATH`) and 6 (prompts and repo overview) need no ADR and are implemented from the design directly. The security requirements for `gate_setup`, `gate_shell` and `ORCH_GATE_STATUS` are written by the security-architect ticket `beads-orch-wej.3` (**pending**); where this ADR names a trust consequence, that ticket owns the requirement text.

## Decision

### 1. `gate_setup` and the gate command are composed into one script

New optional per-repo key `[repos.<db>] gate_setup` (string, default `""`). When it is non-empty, orch passes the gate shell exactly this script (each line ends in LF, no trailing LF after `<command>`):

```
{ <gate_setup>
} || { s=$?; printf setup > "$ORCH_GATE_STATUS"; exit "$s"; }
<command>
```

As a Python expression: `f'{{ {setup}\n}} || {{ s=$?; printf setup > "$ORCH_GATE_STATUS"; exit "$s"; }}\n{command}'`.

- **Same process.** A `{ …; }` group runs in the current shell, so `source`/`.` activation and `export` in the setup reach the command. The newline before `}` replaces the `;` the grouping syntax needs, so a setup ending in a comment still closes the group.
- **Newlines, not `&&`.** Setup and command sit on their own lines, so `;`, `||`, `&&` or a trailing comment in either cannot change how the other is grouped. The command runs only when the group succeeded.
- **Without `gate_setup`** (key missing or `""`) orch passes `<command>` unchanged: the shell's argument list is byte-identical to today's and no `ORCH_GATE_STATUS` is set.
- `gate_setup` is the same text for the attempt gate and the merge gate (Decision 4).

### 2. A setup failure is recognised through a status file outside the worktree

Only when `gate_setup` is non-empty, `run_gate`:

1. creates an empty file with `tempfile.mkstemp(prefix="orch-gate-status-")` in the system temp directory (never inside the worktree, so it cannot be committed by `commit_all` and does not change the tree under test), closes the descriptor;
2. passes its absolute path as `ORCH_GATE_STATUS` via `sh(..., extra_env={"ORCH_GATE_STATUS": <path>})`;
3. after the run (also after a timeout), if the exit status is non-zero, reads at most 64 bytes of it (`errors="replace"`); the stripped content `setup` means *setup failed*;
4. removes the file in a `finally` block (`missing_ok=True`).

A setup failure makes `classify_gate` return `env` regardless of the exit status, and `run_gate` returns the cause `gate setup failed (exit N)` (N = the shell's exit status, which is the setup's own exit status via `exit "$s"`) followed by the last 2500 characters of the output. The existing `env` routing then applies unchanged: attempt gate → `needs-human`, status `open`, no attempt counted; merge gate → `hold_after_env_fault` (`ready-to-merge` kept, `needs-human` added). A zero exit status never reads the file: the gate passed.

**Trust note.** The command (a ticket's `TEST:` line) runs in the same shell and could write `setup` into the same file. Its only effect is an `env` hold with `needs-human` instead of a counted attempt, which a human sees; it can never make a failing gate pass. The `TEST:` line is already the one accepted arbitrary command (security model). Requirement text: `beads-orch-wej.3` (pending).

### 3. `[general] gate_shell` is an argument list; the script is appended

New optional key `[general] gate_shell`, a list of strings, default `["bash", "-lc"]`.

- **Validation** at `Config.load` (so at start of every `orch` command and on every `reload_if_changed`): the value must be a non-empty list whose elements are all non-empty strings; `gate_setup`, when present, must be a string. Otherwise `load` raises `ConfigError` with a message naming the key, e.g. `orch.toml: [general] gate_shell must be a non-empty list of non-empty strings, got 'bash -lc'`. On reload the existing `except Exception` logs `config reload failed: …` and keeps the previous configuration.
- **Run** as `sh([*gate_shell, script], cwd=<worktree>, check=False, timeout=general.timeout_s, group=True, extra_env=…)`. `util.sh` resolves `gate_shell[0]` through `util.resolve` as today. No `shell=True`; no other shell is involved.
- **POSIX requirement.** Decision 1's script uses POSIX `{ }` grouping, `$?` and `printf`, so `gate_setup` requires a POSIX-compatible shell (bash, dash, sh, zsh). This is documented next to both keys; orch does **not** try to detect the shell family. Without `gate_setup` any shell that takes the command as its last argument works.
- **Classification.** `classify_gate` keeps exit 126/127 (POSIX shell conventions) and the anchored first-line rule. The literal `bash` in the pattern is replaced by the configured shell's basename (`re.escape`d, a trailing `.exe` stripped case-insensitively and re-allowed as `(\.exe)?`), still anchored at both ends and still applied to the first non-empty line only (REQ-6).
- **Preflight.** `preflight.check` and `preflight.shell_check` resolve `gate_shell[0]`: by PATH (`shutil.which`) when it has no directory part, otherwise as a path that must be an existing executable file. They probe `[<resolved>, *gate_shell[1:], "test -f .orch-preflight"]` in a temp directory and log `preflight: gate shell is <resolved>`. A failure names the configured program.

### 4. The merge gate runs the repo's full gate

`run_gate` gets a keyword `merge: bool = False`. With `merge=True` the command is the repo's `test_command`; only when that is empty does it fall back to the ticket's `TEST:` line; when both are empty there is no merge gate (passes, as today). `gate_setup` is composed in both cases. `do_merge` passes `merge=True`; `kinds.process_work` passes nothing, so the attempt gate keeps today's selection (`TEST:` line, else `test_command`).

**BREAKING (behaviour):** a ticket whose `TEST:` line is narrower than `test_command` is now checked with the full suite before it merges. That makes narrowed `TEST:` lines safe to write, which the planner prompt then asks for (design Decision 6).

### 5. The gate-shell rule in the security model (design Decision 7)

The security-model sentence in `docs/architecture.md` ("a ticket's `TEST:` line runs via `bash -lc` …") becomes "… runs via the configured gate shell (`[general] gate_shell`, default `bash -lc`) …", and the `AGENTS.md` non-negotiable "The gate runs via `bash -lc <command>` on purpose and nowhere else." becomes:

> The gate runs via the configured gate shell (`[general] gate_shell`, default `bash -lc`) on purpose and nowhere else.

The rule's substance is unchanged: one place runs a shell on ticket text, and it takes an argument list. This ADR does not edit those files; work package 5.3 below applies the wording.

## Rejected alternatives

- **Two separate shell runs** (setup, then command). Activation and exported variables would not carry over to the command, which is the whole point of the key.
- **Prepending `gate_setup && ` as text.** Operator precedence would differ from what the operator wrote: `a && b || c` with setup `s` becomes `s && a && b || c`, so a failing setup runs `c`; a `;` in the command escapes the `&&` entirely.
- **A subshell `( <gate_setup> )`.** Same loss of activation as two runs.
- **A reserved exit code for setup failures.** Any exit code can also come from a test runner or a script, so the signal would be ambiguous.
- **A marker line in the output.** The setup's own output comes first, so the marker would not be the first line, and REQ-6 forbids scanning the whole output.
- **`gate_shell` as one string split by orch.** It needs quoting rules for paths with spaces and invites a shell-like parse; a TOML list says exactly which arguments the program gets.
- **Detecting the shell family to refuse a non-POSIX shell with `gate_setup`.** No reliable check exists across bash, dash, zsh, BusyBox and Windows ports; a wrong guess would block valid setups. The requirement is documented and preflight logs the shell instead.
- **Keeping the `TEST:` line at merge** (today). The last check before the base branch would stay as narrow as a ticket's selection, which is problem 2.

## Consequences and risks

- **Contract changes:** two optional `orch.toml` keys (`[repos.<db>] gate_setup`, `[general] gate_shell`) and one environment variable of the gate process (`ORCH_GATE_STATUS`, set only with `gate_setup`). No result-file field, event, kind or prompt placeholder changes. The defaults keep today's gate invocation byte for byte, except the merge gate selection (Decision 4).
- **Security:** the set of commands orch runs through a shell stays the same (operator `gate_setup` is trusted operator config like `test_command`; ticket text still enters only as the `TEST:` line). The status file is a new tamper surface with only an `env`-hold effect (Decision 2). Requirements: `beads-orch-wej.3`, pending.
- **Risk: `gate_setup` calls `exit`.** The shell ends before the command runs and before the status file is written: `exit 0` makes the gate pass, `exit N` (N ≠ 0) is classified from the exit status and first line like a command failure, not as a setup failure. Documented next to the key ("do not call `exit` in the setup"); a flow test pins that a *failing* setup fails. No pre-check of the setup text (trusted operator config).
- **Risk: a non-POSIX `gate_shell` with `gate_setup`.** The shell reports a syntax error, classified `code` or `env` depending on its first line. Documented requirement; preflight logs the configured shell.
- **Risk: longer merges.** Tickets with narrowed `TEST:` lines run the full suite once more at merge. Accepted; `beads-orch-1zt` reduces redundant full runs later.
- **Risk: setup runs twice** for old `TEST:` lines that still contain activation. Harmless, slightly slower until those tickets are done.
- **Risk: a workspace adds `gate_setup` before upgrading orch.** The old orch ignores unknown keys; if `test_command` was shortened at the same time, the gate runs without activation and fails as an `env` hold. Hence the migration order below.
- **Affected docs and files** (by the implementation, not this ticket): `docs/extending.md` (both keys, the POSIX requirement, the `exit` warning, `ORCH_GATE_STATUS`), template `src/beads_orch/templates/orch.toml` (commented `gate_setup` per repo, commented `gate_shell` in `[general]`), `docs/architecture.md` (security model, gate/merge description, `env` row of the classification table naming the configured shell and the setup failure), `AGENTS.md` (non-negotiable), `docs/security/threat-model.md` (the `TEST:` line row), `docs/agents/architect.md` (the `TEST:` rule shrinks), `planner.md`/`replanner.md` (design Decision 6). `tests/fakes/agent` is unaffected: the prompts' first lines stay, and its `TEST: true` lines stay valid.
- **No new dependency** (ADR-0004): `tempfile`, `re` and `shutil` are standard library.

## Implementation guidance

Work packages map to `openspec/changes/gate-correctness/tasks.md`; the planner (`beads-orch-wej.4`) cuts tickets from them. Every ticket's `TEST:` line is this repo's full gate: `. ~/.venvs/beads-orch-gate/bin/activate && ruff check . && ruff format --check . && PYTHONPATH="$PWD/src" python -m pytest -q` (narrowed only by appending test paths). All packages except the docs-only ones are `security-sensitive` (they touch the gate, subprocesses or config parsing).

**3.1 — compose the script** (`src/beads_orch/gitops.py`):

```python
def gate_script(setup: str, command: str) -> str:
    """The script for the gate shell (ADR-0011 Decision 1); `command` unchanged when setup is empty."""
```

Test `tests/test_gate.py` (new): `gate_script("", "pytest") == "pytest"`; `gate_script("export A=1", 'test "$A" = 1')` run with `["bash", "-lc", …]` and an `ORCH_GATE_STATUS` temp path exits 0; a command `false || true; test "$A" = 1` keeps its meaning; a setup `false` leaves the status file containing `setup` and does not run a command that touches a marker file.

**3.2 — status file and classification** (`gitops.run_gate`, `failures.classify_gate`):

```python
def run_gate(db: str, i: dict, path: Path, merge: bool = False) -> tuple[bool, str, str]: ...
def classify_gate(
    returncode: int, output: str, shell: str = "bash", setup_failed: bool = False
) -> str: ...
```

`setup_failed=True` → `"env"`. `run_gate` passes `shell=C.gate_shell[0]` and runs `[*C.gate_shell, script]` once 5.1 has landed; until then it keeps `["bash", "-lc"]` and the default `shell="bash"` (so 3.x and 5.x can land in either order). The returned `why` for a setup failure starts with `gate setup failed (exit N)`. Flow tests in `tests/test_flow.py`: a repo with `gate_setup = "false"` → attempt count unchanged, `needs-human`, log contains `gate setup failed (exit 1)`; a passing setup with a failing command → counted attempt; no `orch-gate-status-*` file left in `tempfile.gettempdir()` after either run.

**3.3 — docs** (docs-only): `docs/extending.md`, template `orch.toml`, `changelog.d/+gate-correctness-gate-setup.added.md`. Test: `orch init` output contains the commented key and loads.

**4.1 — merge gate** (`gitops.test_cmd(i, db, merge=False)`, `run_gate(..., merge=True)` from `do_merge`). Flow tests: `TEST: true` with a failing `test_command` is not merged and comes back as a gate failure; empty `test_command` → merge gate runs the `TEST:` line; failing `gate_setup` at merge keeps `ready-to-merge` and adds `needs-human`. **4.2** (docs-only): `docs/architecture.md` gate/merge sections and `changelog.d/+gate-correctness-merge-gate.changed.md`.

**5.1 — `gate_shell` config** (`src/beads_orch/config.py`):

```python
class ConfigError(ValueError):
    """orch.toml has a value of the wrong shape; the message names the key."""


DEFAULT_GATE_SHELL: list[str] = ["bash", "-lc"]


def _check_gate_keys(general: dict, repos: dict) -> None: ...  # called from Config.load
```

`Config.load` sets `self.gate_shell: list[str]` (validated, default applied). `cli.main` and `agentcli`'s config load catch `ConfigError`, print it to stderr and exit 2. Tests `tests/test_config.py`: default → `["bash", "-lc"]`; `["/abs/bash", "-lc"]` kept; `"bash -lc"`, `[]`, `["bash", ""]` and `gate_setup = 1` each make `orch status` exit 2 with stderr naming the key; a reload with an invalid value logs `config reload failed` and keeps the old `gate_shell`.

**5.2 — preflight and classifier** (`src/beads_orch/preflight.py`, `failures.py`):

```python
def resolve_gate_shell(
    gate_shell: list[str],
) -> str | None: ...  # PATH when no dir part, else existing executable file
def _shell_probe(argv: list[str]) -> list[str]: ...  # argv = [resolved, *gate_shell[1:]]
```

Messages: `gate shell <prog>: not found` / `gate shell <resolved>: ignores working directory (probe dir: …)`; log `preflight: gate shell is <resolved>`. `bash` leaves the `to_check` dict; the gate shell is checked separately. Tests `tests/test_preflight.py`: a nonexistent temp path fails naming it; an existing configured shell is logged instead of PATH's `bash`; `tests/test_failures.py`: `classify_gate(1, "zsh: line 1: x: command not found", shell="/usr/bin/zsh") == "env"`, the same text on a later line → `code`, `bash.exe` basename matches `bash.exe: …`.

**5.3 — wording** (docs-only): Decision 5 wording in `docs/architecture.md` and `AGENTS.md`, the threat-model row, `docs/extending.md`, template `orch.toml`, `changelog.d/+gate-correctness-gate-shell.added.md`. Check: `grep -rn "bash -lc" AGENTS.md docs/architecture.md` shows only the default wording.

**Error paths:** invalid `gate_shell`/`gate_setup` → `ConfigError`, exit 2 before any work (reload: logged, old config kept); missing or non-cwd-honouring gate shell → preflight exit 2 listing every failure; `mkstemp` failing (`OSError`) → propagates like any other loop error (no silent pass); setup failure → `env` as above; timeout → `code` as today, status file still removed.

## Migration

1. **Upgrade orch first** in every workspace (release with this change, reinstall). Nothing breaks without new keys; the only behaviour change is the full merge gate (Decision 4).
2. **Then**, optionally, move environment setup from `test_command` into `gate_setup`. For this repo (a manual step for the user; `orch.toml` is not part of the change's commits):

   ```toml
   gate_setup   = '. ~/.venvs/beads-orch-gate/bin/activate && export PYTHONPATH="$PWD/src"'
   test_command = 'ruff check . && ruff format --check . && python -m pytest -q'
   ```

3. Shorten the role note in `docs/agents/architect.md`: `TEST:` lines select tests; setup and `PYTHONPATH` come from `gate_setup`.
4. **Rollback:** remove `gate_setup`/`gate_shell` and restore the old `test_command`; older orch versions ignore both keys.

**Amendment 2026-10-25:** `ORCH_GATE_STATUS` is now also set when `attempt_check_command` is set, with the value `check` (ADR-0040).
