# ADR-0010: The `orch-agent` wrapper runs `agentcli` with `-P`

Status: Accepted · Date: 2026-10-10 · Amends ADR-0009 (Decision 2, template bytes) · Builds on ADR-0004, ADR-0007

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0168](0168-legacy-dissolution.md) (D1): exact bytes now name beads_orch.app.cli.agent, not agentcli.

## Context

ADR-0009 Decision 2 fixes the bytes of both generated wrapper files. As Python literals:

> POSIX: `f"#!/bin/sh\nPYTHONPATH='{d}' exec '{py}' -m beads_orch.agentcli \"$@\"\n"`
> Windows: `f'@setlocal DisableDelayedExpansion\r\n@set "PYTHONPATH={d}"\r\n@"{py}" -m beads_orch.agentcli %*\r\n'`

ADR-0009 left one gap open in its Consequences (verbatim):

> The working directory still comes first. `python -m` puts the current directory (the agent's worktree) at `sys.path[0]`, ahead of `PYTHONPATH`. A top-level `beads_orch/` in the agent's working directory would still shadow the pinned package. This was already true under ADR-0007 and is not changed here; whether to add `-P` (Python ≥ 3.11) is filed as beads-orch-m7z.

With `python -m`, `sys.path` starts with the current directory, then the `PYTHONPATH` entries, then the standard library and site-packages. The agent decides the current directory, and it is usually somewhere in its worktree, so worktree code comes before the pin and before the standard library:

- **A `beads_orch/` package in the cwd.** An agent that runs `orch-agent` from `src/` of a self-hosted beads-orch worktree (this repo) imports the ticket's unreviewed `beads_orch`, not the dispatcher's. ADR-0009's pin then does nothing: the `agentcli` contract is out of step with the dispatcher (the version skew of `beads-orch-6rs.18`/`6rs.20`), and worktree code runs inside `agentcli` with the run's config loaded and writes Beads and the result file in orch's name.
- **A top-level module named like a stdlib module** that `agentcli` imports (`json.py`, `argparse.py`, `tempfile.py`, `tomllib.py`) in any project's cwd. It replaces the standard library module inside `agentcli`, and a broken one makes every `orch-agent` call fail.

Security review beads-orch-kda.46 found this as **R-24** (`docs/security/threat-model.md`: STRIDE rows 48 and 49, DFD flow F20). The security architect decided the measure in beads-orch-8ft and amended REQ-15 (excerpt, verbatim):

> with the interpreter always called as `'<py>' -P -m beads_orch.agentcli` (POSIX) / `"<py>" -P -m beads_orch.agentcli` (Windows) so that neither the agent's cwd nor any other directory precedes the pinned `PYTHONPATH` on `sys.path` (R-24); `-I` and `-E` MUST NOT be used, since they drop the pinned `PYTHONPATH`.

The threat model says ADR-0009 Decision 2 still reads `-m` without `-P`, so REQ-15 is ahead of the ADR on this one flag. ADR-0009 is accepted and therefore immutable. A changed template is a changed decision, not a typo fix, so it gets this ADR, following the precedent of ADR-0008 and ADR-0009. This ADR resolves beads-orch-m7z.

## Decision

### 1. `-P` directly before `-m` in both templates; nothing else changes

**POSIX, `<data_dir>/bin/orch-agent`** (written on every platform), two lines, each ending in LF (`\n`), no other bytes:

```
#!/bin/sh
PYTHONPATH='<dir>' exec '<py>' -P -m beads_orch.agentcli "$@"
```

As a Python literal: `f"#!/bin/sh\nPYTHONPATH='{d}' exec '{py}' -P -m beads_orch.agentcli \"$@\"\n"`.

**Windows, `<data_dir>/bin/orch-agent.cmd`** (written on Windows only), three lines, each ending in CRLF (`\r\n`), no other bytes:

```
@setlocal DisableDelayedExpansion
@set "PYTHONPATH=<dir>"
@"<py>" -P -m beads_orch.agentcli %*
```

As a Python literal: `f'@setlocal DisableDelayedExpansion\r\n@set "PYTHONPATH={d}"\r\n@"{py}" -P -m beads_orch.agentcli %*\r\n'`.

The only difference from ADR-0009 Decision 2 is the three bytes `-P ` (dash, capital P, space) inserted directly before `-m` in the interpreter call of each file. Encoding (UTF-8 without BOM), binary-mode write, line endings, `0o755` on the POSIX file and the byte-for-byte test stay as ADR-0009 Decision 2 says. The notes on the Windows lines (`@` per line, `setlocal DisableDelayedExpansion`, quoted `set`) are unchanged.

### 2. `-P` is a constant

`-P` is part of the fixed template text. It is not a variable part, not configurable, and does not depend on the platform, the Python version or anything the agent controls. These parts of ADR-0009 are **unchanged**:

- Decision 1: exactly two variable parts, `<py>` = `sys.executable` and `<dir>` = `str(Path(beads_orch.__file__).parent.parent)`.
- Decision 3: the rejected characters per file and part, the check order and the exit-2 message. `-P` contains none of the rejected characters, and the checks look only at the two parts.
- Decision 4: the pinned `PYTHONPATH` reaches only the `agentcli` process and replaces any caller value; the agent's environment keeps no `PYTHONPATH` (ADR-0007 Decision 3).

### 3. Resulting import path

`-P` (Python ≥ 3.11, which is the `requires-python` floor in `pyproject.toml`) tells Python not to prepend a potentially unsafe path to `sys.path`: under `-m` that is the current directory, under a script it is the script's directory. Inside `agentcli` the import path is then, in order:

1. the pinned directory `<dir>` (from `PYTHONPATH`),
2. the standard library (`python3XX.zip`, `lib/python3.XX`, `lib-dynload`),
3. the interpreter's site-packages (user site first, when enabled).

All three are in the operator zone. Nothing the agent's cwd holds is imported. `sys.flags.safe_path` is `True` inside `agentcli`.

## Rejected alternatives

- **`-I` (isolated mode).** It implies `-E` and `-s` and so ignores `PYTHONPATH`: the pinned directory is dropped and a dispatcher run from `PYTHONPATH` (this repo's gate) has no `beads_orch` in `agentcli` again, which is the gap ADR-0009 closed. REQ-15 forbids it.
- **`-E` (ignore all `PYTHON*` variables).** Same effect on the pin as `-I`. REQ-15 forbids it.
- **`PYTHONSAFEPATH=1` as a second assignment** (POSIX `PYTHONSAFEPATH=1 PYTHONPATH='<dir>' exec …`, Windows a second `@set`). The effect on `agentcli` is the same as `-P`, but the variable is exported into the environment of every process `agentcli` starts (`bd`, `git rev-parse`, and anything a plugin hook starts), so a Python tool among them changes behaviour without asking for it. The templates also get longer, and the Windows file gets a fourth line. `-P` has the same effect and stays local to the one process.
- **`python -c "import sys; sys.path…"` instead of `-m`.** Already rejected in ADR-0009 (a third quoting layer, no longer a plain `-m` call). With `-c`, `sys.path[0]` is the empty string, which also means the cwd, so it would not fix R-24 by itself.
- **`cd` to a fixed directory in the wrapper before `exec`.** `orch-agent result` writes `.orch-result.json` at the git top level of the **cwd** (REQ-17). Changing the cwd changes where the result file goes, and the wrapper would need a third variable part.
- **Leave it and document the risk.** The pin of ADR-0009 would be void exactly in the self-hosted case this repo runs every day, at the cost of three constant bytes.

## Consequences and risks

- **R-24 closes** (STRIDE rows 48 and 49, flow F20) once the implementing ticket below lands; REQ-15 and ADR-0009 Decision 2 (as amended here) agree again.
- **Plugin modules named in `[plugins] modules` are no longer found in the agent's cwd** inside `agentcli`. They must be importable from the pinned directory or the interpreter's site-packages, which is where the dispatcher finds them as well when it is started as the `orch` console script. Plugin `files` are loaded by path relative to the config's home (`hooks.load_plugins`) and are not affected. A plugin that was only found through the agent's cwd was a case of R-24, not a feature.
- **No migration for workspaces.** `orch run` rewrites both wrapper files at every start (REQ-15), so the next start writes the new bytes. Rollback: reinstall the previous version and restart `orch run`.
- **No contract change.** No new configuration key, result-file field, event, kind or prompt placeholder. `docs/extending.md`, the template `src/beads_orch/templates/orch.toml` and `tests/fakes/agent` need no change. `$ORCH` still renders as `orch-agent`.
- **No new dependency.** `pyproject.toml` keeps `dependencies = []` (ADR-0004); `-P` is an interpreter flag of the existing floor version.
- **Remaining risk** (from R-24's residual): a `.pth` file or package an agent installs into the user site-packages is still on `sys.path`. That is the reinstall case of R-8/R-13, and the deliberate case is the non-goal `beads-orch-yjj`.
- `docs/architecture.md` keeps its structure; its `agentcli` sentence now says `python -P -m beads_orch.agentcli` and cites this ADR next to ADR-0007 and ADR-0009.

## Implementation guidance

Two tickets implement and prove this ADR. Both use the repo's full gate as their `TEST:` line.

1. **beads-orch-kda.55** — "Run agentcli with -P in both orch-agent wrapper templates" (`role:impl-simple`, `security-sensitive`: it changes an executable agents run). Depends on this ticket. Changes only the two constants in `src/beads_orch/agents.py`:

   ```python
   POSIX_WRAPPER = "#!/bin/sh\nPYTHONPATH='{d}' exec '{py}' -P -m beads_orch.agentcli \"$@\"\n"
   CMD_WRAPPER = '@setlocal DisableDelayedExpansion\r\n@set "PYTHONPATH={d}"\r\n@"{py}" -P -m beads_orch.agentcli %*\r\n'
   ```

   (`CMD_WRAPPER` may stay split over several string literals as it is today, as long as the concatenated value is exactly this.) It updates the expected bytes in `tests/test_agent_wrapper.py::test_templates_exact_bytes` (REQ-15 case (a)):

   - `render_wrappers("/v/bin/python", "/s/src", windows=False)` == `{"orch-agent": b"#!/bin/sh\nPYTHONPATH='/s/src' exec '/v/bin/python' -P -m beads_orch.agentcli \"$@\"\n"}`
   - `render_wrappers(r"C:\v\python.exe", r"C:\s\src", windows=True)["orch-agent.cmd"]` == `b'@setlocal DisableDelayedExpansion\r\n@set "PYTHONPATH=C:\\s\\src"\r\n@"C:\\v\\python.exe" -P -m beads_orch.agentcli %*\r\n'`

   and adds `changelog.d/+beads-orch-kda.55.security.md` (one sentence: the `orch-agent` wrapper no longer imports modules from the agent's working directory). No other function, check or error message changes; `check_wrapper_parts` and its tests stay as they are.

2. **beads-orch-kda.56** — "Test that the orch-agent wrapper ignores modules in the cwd" (`role:test`, `security-sensitive`). Depends on kda.55. New file `tests/test_req_wrapper_cwd.py`, no production code. It proves REQ-15 case (f): after `orch run --once` in the workspace fixture, run the written wrapper with `--help` from a temp cwd holding a `beads_orch/` package (`__init__.py` and `agentcli.py` each writing a marker file) and top-level `json.py`, `argparse.py` and `tempfile.py` each writing a marker → exit 0, lists exactly `ask`, `backlog`, `result`, and no marker file exists; the same from a temp cwd with only a `beads_orch/` package whose `agentcli.py` exits 3 → exit 0. Run the wrapper with an argument list (no `shell=True`) and an environment without `PYTHONPATH`. On POSIX it runs `<data_dir>/bin/orch-agent`; a Windows-only variant (`pytest.mark.skipif(sys.platform != "win32", reason="cmd.exe wrapper")`) runs `orch-agent.cmd`.

Error paths: none new. `-P` cannot fail on the supported floor (Python ≥ 3.11); an older interpreter is already refused by `requires-python` at install time and would exit 2 with `Unknown option: -P` on every `orch-agent` call, which the REQ-15 case (a) `--help` check in the flow test would show.

## Migration

None beyond restarting `orch run`, which rewrites both wrapper files with `-P`. No `orch.toml`, result-file or stored-data change.
