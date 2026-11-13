# ADR-0009: The `orch-agent` wrapper pins the import path of the running package

Status: Accepted · Date: 2026-10-10 · Amends ADR-0007 (Decision 1, fixed template) · Builds on ADR-0004

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0010](0010-orch-agent-wrapper-safe-path.md) (D2): -P inserted before -m in both templates; [ADR-0168](0168-legacy-dissolution.md) (D2): module in template bytes now beads_orch.app.cli.agent.

## Context

ADR-0007 Decision 1 fixes the generated wrapper `<data_dir>/bin/orch-agent`, and on Windows also `orch-agent.cmd`, as a template with one variable part:

> POSIX (`sh`): `#!/bin/sh` followed by `exec '<sys.executable>' -m beads_orch.agentcli "$@"`; the path is enclosed in single quotes. A path containing `'` is rejected at startup.
> Windows (`.cmd`): `@"<sys.executable>" -m beads_orch.agentcli %*`; the path is enclosed in double quotes. A path containing `"` or `%` is rejected at startup.
> The only variable part is the interpreter path `sys.executable`.

ADR-0007 Decision 3 removes `PYTHONPATH` (and `VIRTUAL_ENV`, `PYTHONHOME`, `ORCH_CONFIG`) from the agent's environment.

Together these assume that `beads_orch` is installed into the interpreter `sys.executable`. That does not always hold. `openspec/changes/agent-hardening/design.md` Decision 5 names "no distribution (running from `PYTHONPATH`)" as a supported shape, and this repo's own gate runs that way:

```
. ~/.venvs/beads-orch-gate/bin/activate && ruff check . && ruff format --check . && PYTHONPATH="$PWD/src" python -m pytest -q
```

The gate venv has no `beads_orch` installed. The `tests/test_flow.py` workspace fixture starts orch as `sys.executable -m beads_orch`, which imports the package from `PYTHONPATH`. When the fake agent starts calling `orch-agent` (agent-hardening tasks 3.4 and 6.3), the wrapper starts `<sys.executable> -m beads_orch.agentcli` in the scrubbed environment, where `PYTHONPATH` is gone. Two things can go wrong:

- **No installed copy:** `ModuleNotFoundError: No module named 'beads_orch'`. Every `ask`, `backlog` and `result` call in `tests/test_flow.py` fails, including `test_full_flow`.
- **A different installed copy** (for example an older `pip install` in the same interpreter): `agentcli` comes from that copy, not from the code the dispatcher runs. The agent gets a different contract than the one the dispatcher checks, which is the version skew that caused `beads-orch-6rs.18` and `6rs.20`.

The planner found this gap in beads-orch-kda.6 and asked. The human answered (verbatim):

> A) The wrapper also pins the import path of the running package: POSIX 'PYTHONPATH='<dir>' exec '<py>' -m beads_orch.agentcli "$@"', Windows 'setlocal' + 'set "PYTHONPATH=<dir>"', with <dir> = Path(beads_orch.__file__).parent.parent and the same quote/percent rejection for <dir>. The value applies only to the agentcli process and is not exported to the agent. Amend ADR-0007 D1 and REQ-15 (2 variable parts) in an arch + security-arch ticket first.

ADR-0007 is accepted and therefore immutable. A second variable part in the wrapper is a changed decision, not a typo fix, so it gets this ADR, following the precedent of ADR-0008. It amends only the **"Fixed template"** bullet of ADR-0007 Decision 1. The rest of Decision 1 (location, rewrite at every start, `0o755`, `$ORCH` = `orch-agent`, subcommands as amended by ADR-0008) and Decisions 2–4 are unchanged. In particular Decision 3 is unchanged: the agent's environment still contains no `PYTHONPATH`.

The security requirement for the wrapper (REQ-15 in `docs/security/threat-model.md`) still says "only variable part is `sys.executable`". The dependent `role:security-arch` ticket beads-orch-kda.12 amends it. This ADR does not edit `docs/security/`.

The role rule "prefer a hook over a change to the loop" does not apply: the wrapper is written by `orch run` before any dispatch, and a hook cannot be relied on to write it.

## Decision

### 1. Two variable parts: the interpreter and the package's import directory

The wrapper template has exactly **two** variable parts. Both come from the running dispatcher process and are computed once, when `orch run` writes the wrapper:

| Placeholder | Value | Example (this repo's gate) |
|---|---|---|
| `<py>` | `sys.executable` | `/home/vscode/.venvs/beads-orch-gate/bin/python` |
| `<dir>` | `str(Path(beads_orch.__file__).parent.parent)` | `/workspaces/.orch-worktrees/beads-orch/<ticket>/src` |

`<dir>` is the directory that contains the `beads_orch` package the dispatcher imported. It is always absolute, because Python sets an imported module's `__file__` to an absolute path even when the `PYTHONPATH` entry was relative. For the other install shapes it is:

- **regular install** (pip, pipx): the interpreter's `site-packages`, which is already on its `sys.path`, so pinning it changes nothing about where `beads_orch` comes from;
- **editable install** (`pip install -e`): the checkout's `src` directory, which is where the editable finder points anyway;
- **zip import**: the archive path; `PYTHONPATH` accepts zip files.

Ticket text, prompt text, configuration values and environment variables never reach the wrapper. The only inputs are the two values above.

### 2. Exact bytes of both templates

**POSIX, `<data_dir>/bin/orch-agent`** (written on every platform), two lines, each ending in LF (`\n`), no other bytes:

```
#!/bin/sh
PYTHONPATH='<dir>' exec '<py>' -m beads_orch.agentcli "$@"
```

As a Python literal: `f"#!/bin/sh\nPYTHONPATH='{d}' exec '{py}' -m beads_orch.agentcli \"$@\"\n"`.

**Windows, `<data_dir>/bin/orch-agent.cmd`** (written on Windows only, as before), three lines, each ending in CRLF (`\r\n`), no other bytes:

```
@setlocal DisableDelayedExpansion
@set "PYTHONPATH=<dir>"
@"<py>" -m beads_orch.agentcli %*
```

As a Python literal: `f'@setlocal DisableDelayedExpansion\r\n@set "PYTHONPATH={d}"\r\n@"{py}" -m beads_orch.agentcli %*\r\n'`.

Both files are encoded as UTF-8 without BOM and written in binary mode (`Path.write_bytes` of the encoded string, or the temp-file-and-`os.replace` write of REQ-16 in binary mode), so Python never translates line endings. A test compares the files byte for byte against these literals.

Notes on the Windows lines:

- Each line starts with `@` instead of a leading `@echo off`. This keeps ADR-0007's style and does not change the caller's echo state.
- `setlocal DisableDelayedExpansion` scopes the `set` to this batch file and turns off `!`-expansion explicitly, so a `!` in `<dir>` or `<py>` stays literal even where the registry turns delayed expansion on by default. The implicit `endlocal` at the end of the batch file keeps the exit status of the `"<py>"` line, which becomes the wrapper's exit status.
- `set "NAME=value"` with the quotes around the whole assignment makes `&`, `|`, `<`, `>`, `^` and spaces in `<dir>` literal and adds no trailing space to the value.

### 3. Rejected characters: per file, per part, before any dispatch

`orch run` checks both parts before it writes anything and before any dispatch. Two kinds of character are rejected:

- **Quoting characters of every file written.** `'` ends the single-quoted strings of the POSIX file (ADR-0007). `"` ends the double-quoted strings of the `.cmd` file and `%` expands a variable there (ADR-0007). The POSIX file is written on every platform (ADR-0007 Decision 1), so a Windows dispatcher checks `'` as well. ADR-0007 already implied this; this ADR states it explicitly.
- **The path-list separator `os.pathsep` in `<dir>`** (`:` on POSIX, `;` on Windows). A separator would split `PYTHONPATH` into two entries, and the second would be a relative path that Python resolves against the agent's working directory, so the agent's worktree could supply `beads_orch`. This is the one addition beyond the human answer's "same quote/percent rejection", and the template requires it. The interpreter for both Windows files is a Windows Python, which splits `PYTHONPATH` at `;`, so a drive letter's `:` is allowed on Windows.

Written out:

| Platform | `<py>` must not contain | `<dir>` must not contain |
|---|---|---|
| POSIX (`os.name != "nt"`; only `orch-agent` is written) | `'` | `'` `:` |
| Windows (`os.name == "nt"`; `orch-agent` and `orch-agent.cmd` are written) | `'` `"` `%` | `'` `"` `%` `;` |

A rejected part stops `orch run` with exit status `2`, before any dispatch and before writing either file, and prints one line to stderr naming the part and the character:

```
orch run: cannot write the orch-agent wrapper: the interpreter path (sys.executable) contains "'"
orch run: cannot write the orch-agent wrapper: the package directory (beads_orch import path) contains ";"
```

Format: `orch run: cannot write the orch-agent wrapper: the <part> contains "<char>"`, where `<part>` is `interpreter path (sys.executable)` or `package directory (beads_orch import path)` and `<char>` is the first rejected character found when scanning the string from the start. `<py>` is checked before `<dir>`. The message names the part and the character, never the full path, so it is the same constant shape as ADR-0007's message.

### 4. The pinned value reaches only the `agentcli` process

- **POSIX:** `PYTHONPATH='<dir>'` is an assignment prefix on the `exec` line. The shell exports it only into the environment of the command it executes, which is the Python process that replaces the shell. Nothing else sees it.
- **Windows:** the `set` runs inside `setlocal`, so the value exists only until the batch file ends, also when the wrapper is started with `call` from another batch file.
- In both cases the wrapper is a child process of the agent, so it cannot change the agent's own environment. **The agent's environment keeps no `PYTHONPATH`: ADR-0007 Decision 3 is unchanged.**
- The pinned value **replaces** any `PYTHONPATH` the caller has; it is not appended to. Since Decision 3 removes `PYTHONPATH` from the agent environment, a caller value can only come from the agent setting it itself, and replacing it keeps the import path fixed.
- Processes that `agentcli` starts inherit the value: its `bd` calls (`cli.cmd_ask`/`cmd_backlog` through `beads`) and `git rev-parse` for `result`. Neither imports `beads_orch`, and the value names only the package directory the dispatcher already uses, so this is harmless. A plugin hook that `hooks.load_plugins()` loads inside `agentcli` sees the value too, which is the same package directory the dispatcher uses.

## Rejected alternatives

- **Keep `PYTHONPATH` in the agent environment** (do not scrub it in ADR-0007 Decision 3). It would reach the agent itself and every tool the agent runs, including the agent's own test runs, which then import the dispatcher's package instead of the ticket's. That is exactly the cross-talk ADR-0007 removes, and it re-reveals the dispatcher's source location to every process.
- **Add `PYTHONPATH` only when `importlib.metadata` finds no `beads-orch` distribution** (option B in beads-orch-kda.6). Installed dispatchers would keep the one-variable template, but the wrapper would then import a different copy whenever an installed distribution and a `PYTHONPATH` copy coexist (the version-skew case above), and there would be two templates to test and reason about. The human chose A.
- **Write a `.pth` file** into the interpreter's `site-packages` pointing at `<dir>`. It changes the interpreter for every process that uses it, not just `agentcli`, persists after `orch` exits, needs write access to `site-packages`, and is a change to the install that the install check (design Decision 5) would then have to tolerate.
- **Require an installed distribution** (option C: `pip install -e` into a per-worktree venv for the gate and tests). It turns a supported run shape (design Decision 5) into an error, makes every gate run slower and stateful, and needs changes to `docs/development.md`, `orch.toml` and every workspace that runs orch from source.
- **`python -c "import sys; sys.path.insert(0, '<dir>'); …"`** instead of `PYTHONPATH`. The path would be embedded inside Python source inside a shell or batch string, which needs a third quoting layer, and the wrapper would no longer be a plain `-m` call.
- **`<dir>` resolved with `Path.resolve()`.** Resolving symlinks could point the wrapper at a different directory than the one the dispatcher imported from (for example a symlinked checkout). The value the dispatcher actually used is `__file__` as given, which is already absolute.

## Consequences

- **REQ-15 must change** from "only variable part is `sys.executable`" to two variable parts with the rejection rules of Decision 3. That is beads-orch-kda.12 (`role:security-arch`), which depends on this ADR. Until it lands, REQ-15 and this ADR disagree; the wrapper ticket waits for both.
- **The wrapper reveals the package directory** as well as the interpreter to an agent that reads `<data_dir>/bin/orch-agent`. This is the same exposure ADR-0007 accepted for the interpreter path, under the same non-goal (a deliberately hostile agent, `beads-orch-yjj`).
- **Installed dispatchers pin `site-packages`.** `PYTHONPATH` entries come before the standard library on `sys.path`, so a distribution in `site-packages` that shadows a stdlib module name would now win inside `agentcli`. No such distribution installs on Python ≥ 3.11 in practice (old backports such as `dataclasses` or `enum34` declare older Python versions), and the dispatcher's own process already imports from the same `site-packages`. Accepted.
- **Windows paths containing `'` are rejected**, as ADR-0007 already implied by writing the POSIX file on Windows. A user directory like `C:\Users\O'Brien\…` stops `orch run` with the Decision 3 message. Workaround: install orch (pipx) or the gate venv under a path without `'`.
- **The working directory still comes first.** `python -m` puts the current directory (the agent's worktree) at `sys.path[0]`, ahead of `PYTHONPATH`. A top-level `beads_orch/` in the agent's working directory would still shadow the pinned package. This was already true under ADR-0007 and is not changed here; whether to add `-P` (Python ≥ 3.11) is filed as beads-orch-m7z.
- No new module, configuration key, result-file field, event, kind or prompt placeholder. `orch.toml`, the template `src/beads_orch/templates/orch.toml`, `tests/fakes/agent` and `docs/extending.md` need no change from this ADR (the planned `orch-agent` documentation in beads-orch-kda.19 should describe the wrapper as "interpreter and package directory of the running orch"). `pyproject.toml` keeps `dependencies = []` (ADR-0004: `sys` and `pathlib` are stdlib).
- `docs/architecture.md` keeps its structure; its `agentcli` sentence now cites this ADR next to ADR-0007.

## Implementation guidance

One ticket implements this ADR: **agent-hardening task 3.2, beads-orch-kda.16** ("Write the orch-agent wrapper at the start of orch run"), which already names this ADR as its contract. Its proving tests are in beads-orch-kda.32 (or in kda.16 itself if the planner keeps them together). The ticket is `security-sensitive` (it writes an executable that agents run). Its `TEST:` line is the repo's full gate.

Suggested shape in `src/beads_orch/agents.py` (the module kda.16 names):

```python
POSIX_WRAPPER = "#!/bin/sh\nPYTHONPATH='{d}' exec '{py}' -m beads_orch.agentcli \"$@\"\n"
CMD_WRAPPER = '@setlocal DisableDelayedExpansion\r\n@set "PYTHONPATH={d}"\r\n@"{py}" -m beads_orch.agentcli %*\r\n'


class WrapperPathError(Exception):
    """One-line message for stderr; orch run prints it and exits 2 before any dispatch."""


def wrapper_parts() -> tuple[str, str]:
    """(sys.executable, str(Path(beads_orch.__file__).parent.parent))."""


def check_wrapper_parts(py: str, d: str, *, windows: bool) -> None:
    """Apply ADR-0009 Decision 3 (py before d, first rejected character); raise WrapperPathError."""


def render_wrappers(py: str, d: str, *, windows: bool) -> dict[str, bytes]:
    """{'orch-agent': POSIX bytes} plus {'orch-agent.cmd': CMD bytes} when windows; UTF-8, no BOM."""
```

`windows` is `os.name == "nt"` at the call site and a parameter in the helpers, so tests cover both templates and both rule sets on every platform without monkeypatching `os.name`. `str.format` is safe here because the templates contain no other braces and the parts are checked before formatting. Write each file as REQ-16 requires (temp file in `<data_dir>/bin`, then `os.replace`), in binary mode; then `chmod 0o755` on the POSIX file.

Tests (offline, in `tests/test_agent_wrapper.py` and `tests/test_flow.py`):

1. `render_wrappers("/v/bin/python", "/s/src", windows=False)` equals exactly `{"orch-agent": b"#!/bin/sh\nPYTHONPATH='/s/src' exec '/v/bin/python' -m beads_orch.agentcli \"$@\"\n"}`.
2. `render_wrappers(r"C:\v\python.exe", r"C:\s\src", windows=True)["orch-agent.cmd"]` equals exactly `b'@setlocal DisableDelayedExpansion\r\n@set "PYTHONPATH=C:\\s\\src"\r\n@"C:\\v\\python.exe" -m beads_orch.agentcli %*\r\n'`.
3. Each row of Decision 3 (both parts, both platforms): `check_wrapper_parts` raises with the message naming the part and the character; `C:\s\src` passes with `windows=True`.
4. After `orch run --once` in the workspace fixture (orch started from `PYTHONPATH`, as the gate does), `<data_dir>/bin/orch-agent` equals the POSIX template rendered with the test process's `sys.executable` and the fixture's `src` directory, and running it with `--help` in the scrubbed environment (no `PYTHONPATH`) exits 0 and lists `ask`, `backlog`, `result`. This is the regression test for the gap found in beads-orch-kda.6.
5. The environment-dumping fake agent of task 3.3 (beads-orch-kda.18, tests in beads-orch-kda.30) shows no `PYTHONPATH` key in the agent's environment, so Decision 4's "not exported" holds end to end. This is an existing REQ-12 assertion; kda.16 only checks that it still passes.
6. *Windows only* (`pytest.mark.skipif(sys.platform != "win32", reason="cmd.exe wrapper")`): running `orch-agent.cmd --help` with `PYTHONPATH` unset exits 0, and a `<dir>` containing `!` and `&` (in a temp directory copy of the package) still imports.

## Migration

No `orch.toml`, result-file or stored-data change. Nothing beyond ADR-0007's migration:

- **Upgrade.** Restart `orch run`; it rewrites both wrapper files at start, now with the pinned package directory.
- **Workspaces that run orch from source with `PYTHONPATH`** (like this repo's gate) gain a working `orch-agent`; without this ADR they would have had none.
- **Paths with `:` (POSIX) or `;` (Windows) in the package directory, or `'` in either path on Windows,** now stop `orch run` with exit 2 and the Decision 3 message. Move the checkout or install to a path without these characters.
- **Rollback.** Reinstall the previous version and restart `orch run`; it rewrites the wrapper in the ADR-0007 form.
