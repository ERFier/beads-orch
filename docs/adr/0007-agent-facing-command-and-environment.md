# ADR-0007: Agent-facing command `orch-agent` and the agent environment contract

Status: Accepted · Date: 2026-10-10 · Builds on ADR-0001, ADR-0004, ADR-0006

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0008](0008-agent-free-text-on-stdin.md) (D1): ask/backlog free text as a JSON object on stdin; [ADR-0009](0009-orch-agent-wrapper-import-path.md) (D1): wrapper template gets a second variable part, pinned PYTHONPATH; [ADR-0010](0010-orch-agent-wrapper-safe-path.md) (D1): wrapper runs python -P (via ADR-0009 D2); [ADR-0015](0015-agent-strategies-and-failure-classes.md) (D2, D3, D4): result writes to ORCH_RESULT_FILE; env gains it; unpause refused; [ADR-0017](0017-result-path-in-the-prompt.md) (D2): hand-written result file at $RESULT_PATH named in bundled prompts; [ADR-0051](0051-id-allocation.md) (D1): new orch-agent subcommand ids.

## Context

Agents are started by `agents.run_agent` through `util.sh(..., extra_env=bd_env(db) | {ORCH_DB, ORCH_TICKET, ORCH_CONFIG})`. `util.sh` starts from `os.environ.copy()`, so an agent inherits everything the dispatcher has, including an activated venv's `PATH`, `VIRTUAL_ENV` and `PYTHONPATH`. `config.py` sets `C.orch_cmd = f"{sys.executable} -m beads_orch"`, and `agents.render` puts that string into every prompt as `$ORCH`. `config.find_config` prefers `$ORCH_CONFIG` over the working directory, so any `orch` an agent starts targets the real workspace.

Running `orch` on its own repo (`openspec/changes/agent-hardening/proposal.md`) showed what that contract allows:

- **`beads-orch-6rs.18` and `beads-orch-6rs.20` — agents broke the dispatcher's install.** The agents reused the interpreter that `$ORCH` and the inherited venv revealed, found the installed `orch` lacked their branch's code, and "repaired" it with `pip install -e`. The first one crashed the running dispatcher.
- **`beads-orch-782.21` — an agent ran a second real dispatcher.** While debugging a test, the agent ran `python -m beads_orch run --once` in a temp workspace. The inherited `ORCH_CONFIG` won over the working directory, so a real dispatcher ran against the real workspace for about 18 minutes: it dispatched tickets, merged two, and died with the agent session, leaving four approved but unmerged tickets and lost state writes.

The full technical design is `openspec/changes/agent-hardening/design.md`. This ADR records the durable boundaries of design Decisions 1–4 and the environment part of Decision 10: the agent-facing command, how it finds its run, the agent environment, and the refusal guard. The install fingerprint, the lifecycle guard, the result command's validation, the orphan listing, the prompt rules and the leftover-process scan (design Decisions 5–10) are planned from the design directly and are not decided here. This ADR does **not** decide security requirements: the threat model and REQ-* for this change are the dependent `role:security-arch` ticket.

The role rule "prefer a hook over a change to the loop" does not apply: a hook can never stop the loop and does not run unconditionally, while the environment an agent starts with and the refusal of dispatcher commands must hold whether or not a plugin is loaded.

Non-goal (design): protection against a deliberately hostile agent. The agent runs with the operator's privileges and can still find the interpreter on disk or unset a variable. OS isolation is `beads-orch-yjj`.

## Decision

### 1. `orch-agent` is a generated wrapper in the data directory, not a console script

`orch run` writes `<data_dir>/bin/orch-agent` at its start, and on Windows also `<data_dir>/bin/orch-agent.cmd`, where `<data_dir>` is `C.data` (`[workspace] data_dir`, default `.orchestra`). The wrapper runs `<sys.executable> -m beads_orch.agentcli` with all its arguments. Decision 3 prepends `<data_dir>/bin` to the agent's `PATH`.

- **Fixed template.** The only variable part is the interpreter path `sys.executable`. Ticket text, prompt text and configuration values never reach the wrapper.
  - POSIX (`sh`): `#!/bin/sh` followed by `exec '<sys.executable>' -m beads_orch.agentcli "$@"`; the path is enclosed in single quotes. A path containing `'` is rejected at startup.
  - Windows (`.cmd`): `@"<sys.executable>" -m beads_orch.agentcli %*`; the path is enclosed in double quotes. A path containing `"` or `%` is rejected at startup.
  - A rejected path stops `orch run` before any dispatch with exit status `2` and a message naming the offending character.
- **Rewritten at every `orch run` start**, so a stale wrapper from an earlier install is replaced. The POSIX file is made executable (`0o755`).
- **`$ORCH` renders as plain `orch-agent`.** `C.orch_cmd` becomes the constant `"orch-agent"`; prompts no longer contain the interpreter or install path.
- **Subcommands:** `ask`, `backlog`, `result`. `ask` and `backlog` take the same arguments as `orch ask` and `orch backlog`, so existing `$ORCH ask` and `$ORCH backlog` lines keep working.

Rejected:
- *A `[project.scripts]` console-script entry point.* It would live in the interpreter's scripts directory, which Decision 3 removes from the agent's `PATH`; with pipx that directory is not on `PATH` at all. The generated wrapper works for every install method.
- *An absolute path to the interpreter or the console script in the prompt.* It reveals the venv again, which caused the original incidents.

### 2. `orch-agent` finds its run through `ORCH_AGENT_CONFIG`

`run_agent` passes `ORCH_AGENT_CONFIG=<str(C.path)>` (the resolved path of the run's `orch.toml`; `Config.load` already resolves it) together with `ORCH_DB` and `ORCH_TICKET`.

- **Only `beads_orch.agentcli` reads `ORCH_AGENT_CONFIG`.** `config.find_config` keeps ignoring it; it keeps honouring `--config`, `$ORCH_CONFIG` and the working directory as today.
- `agentcli` loads that config (`C.load(Path(os.environ["ORCH_AGENT_CONFIG"]))`, then `hooks.load_plugins()` as `cli.main` does) and calls the existing `cli.cmd_ask` and `cli.cmd_backlog`, so the behaviour, including the idempotency of `backlog` (decisions.md, 2026-10-10), is shared and not copied. The database comes from `ORCH_DB` through the existing `cli.agent_db`.
- **Outside an agent run** (`ORCH_AGENT_CONFIG` unset or empty) every subcommand exits non-zero with a fixed message that it is only available inside agent runs and that `orch ask`/`orch backlog` are the commands for humans. An unknown subcommand exits non-zero listing `ask`, `backlog` and `result` and changes nothing.
- **`orch-agent result`** writes `.orch-result.json` into the git top level of the current working directory (`git rev-parse --show-toplevel`), where `run_agent` reads it; when the working directory is not inside a git work tree it writes into the working directory. So it works from any subdirectory of the worktree. Its input validation and atomic write are design Decision 7; this ADR fixes only where it writes. Writing replaces, never appends (decisions.md, 2026-10-10).

Amended by ADR-0015 (Decision 5): `orch-agent result` writes to the path in `ORCH_RESULT_FILE`, which `run_agent` now passes and `agentcli` checks; the git top-level rule above applies only when the variable is unset.

Rejected: *a per-run binding file* (for example `<data_dir>/runs/<id>.json` naming workspace, database and ticket). It adds state that must be cleaned up after crashes and gains nothing over the environment variables orch already sets per run.

### 3. Agent environment: scrub by name, keep everything else

`util.sh` gets an optional keyword `scrub` (default off). Only `agents.run_agent` passes it. The acceptance gate (`gitops.run_gate`, `do_merge`), every `bd` call (`beads`) and every other `sh` call do not, so they keep inheriting orch's environment until the gate gets its own environment (`beads-orch-edl`).

When `scrub` is set, `sh` builds the child environment as `os.environ.copy()`, then:

1. removes `ORCH_CONFIG`, `VIRTUAL_ENV`, `PYTHONHOME` and `PYTHONPATH`;
2. drops every `PATH` entry that resolves (`os.path.realpath`, `os.path.normcase` on Windows) to `sysconfig.get_path("scripts")` of the running interpreter, or to `$VIRTUAL_ENV/bin` (`$VIRTUAL_ENV\Scripts` on Windows) when `VIRTUAL_ENV` was set in orch's environment; the other entries keep their order;
3. prepends `<data_dir>/bin` to `PATH`;
4. applies `extra_env` last, as today.

Suggested shape: `scrub: Path | None` — the directory to prepend, so `sh` needs no config import; `None` means no scrubbing. The `PATH` filter is a pure helper in `util` (`scrub_env(env: dict[str, str], bin_dir: Path) -> dict[str, str]`) so it is unit-testable without starting a process.

**Agent environment contract** after this ADR. orch sets for every agent run:

| Variable | Value |
|---|---|
| `ORCH_DB` | the run's database name (unchanged) |
| `ORCH_TICKET` | the run's ticket id (unchanged) |
| `BEADS_DIR` | from `bd_env(db)` (unchanged) |
| `ORCH_AGENT_CONFIG` | **new**, Decision 2 |
| `ORCH_RUN_ID` | **new**, a fresh `uuid.uuid4()` string per run; the marker orch uses after the run to find processes the run left behind (design Decision 10; the scan itself is planned from the design) |
| `PATH` | **changed**: `<data_dir>/bin` first, orch's scripts/venv directories removed |

and removes `ORCH_CONFIG` (**agents no longer receive it**), `VIRTUAL_ENV`, `PYTHONHOME` and `PYTHONPATH`.

Rejected: *an allowlist environment* (start from an empty environment and copy known names). It would drop tools, credentials, proxies and configuration the agent CLIs need, in ways that differ per tool and per user. A blocklist removes exactly what caused the incidents.

### 4. Refusal guard keyed on the resolved config path

In `cli.main`, after `C.load(find_config(a.config))`, the commands `run`, `plan`, `approve`, `answer` and `notify` exit with status `2` and a fixed message ("dispatcher commands are not available inside an agent run") — before `load_plugins()` and before any side effect — when:

- `ORCH_AGENT_CONFIG` is set, and
- `os.path.samefile(os.environ["ORCH_AGENT_CONFIG"], C.path)` is true. An `OSError` from `samefile` (for example the variable names a missing file) means "not the same file": the command is not refused.

All other commands (`init`, the read-only `status`, `pending`, `questions`, `prompts`, `spec-constitution`, and `ask`/`backlog`) and every command against another workspace's config work unchanged. The message is a constant; it never contains environment or ticket text.

The refused set is a fixed set of subcommand names, `{"run", "plan", "approve", "answer", "notify"}`. There is no `spec` subcommand (spec input goes through `plan --spec`/`--change`), so none is listed; a later workspace-acting command must be added to the set when it is introduced. The read-only `spec-constitution` is not in the set.

Relation to the instance lock (ADR-0006 Decision 5, as amended by `os-instance-lock`): the lock already prevents a second `orch run` on the same data directory, but only for `run`. The guard additionally covers `plan`, `approve`, `answer` and `notify`, which the lock does not cover, and it gives a clear message instead of a lock error. Both stay; neither replaces the other.

Amended by ADR-0015 (Decision 6): the new command `unpause` joins the refused set, which becomes `{"run", "plan", "approve", "answer", "notify", "unpause"}`.

Rejected: *refusing every dispatcher command inside an agent run* (any `orch` with `ORCH_AGENT_CONFIG` set). This repo's own tests start `python -m beads_orch run` in temp workspaces from inside agent runs; refusing those would break every self-hosted agent's test run.

## Rejected alternatives

Consolidated (each notes the decision it belongs to):

- **A `[project.scripts]` entry point for `orch-agent`** — Decision 1.
- **An absolute interpreter or script path in the prompt** — Decision 1.
- **A per-run binding file instead of `ORCH_AGENT_CONFIG`** — Decision 2.
- **An allowlist agent environment** — Decision 3.
- **Refusing every `orch` command inside an agent run** — Decision 4.
- **A plugin hook instead of changing `agents`/`util`/`cli`** — Context; a hook cannot enforce the environment or the refusal unconditionally.

## Consequences

- One module joins the package: `src/beads_orch/agentcli.py`, stdlib only (ADR-0004; `pyproject.toml` keeps `dependencies = []`). It imports `cli` and `config` (and `hooks` for plugin loading, as `cli` does); nothing imports it. `docs/architecture.md` gains its row and its place in the dependency line.
- **`$ORCH` changes value** from `<sys.executable> -m beads_orch` to `orch-agent`. Custom prompts that use `$ORCH ask` and `$ORCH backlog` keep working unchanged, because `orch-agent ask`/`backlog` take the same arguments. Prompts that hard-code `python -m beads_orch ask` still work against the same workspace, since `ask` and `backlog` are not refused, but they do not benefit from the hiding.
- **Agents no longer receive `ORCH_CONFIG`.** An agent script that relied on it must use `orch-agent` or pass `--config`. This is a documented environment change; the implementation ships a `changed` fragment and updates the agent contract in `docs/architecture.md` and the placeholders/environment section of `docs/extending.md`.
- The agent's `PATH` no longer contains orch's interpreter scripts directory or the active venv's `bin`/`Scripts`. Tools installed only there are not visible to agents; tools elsewhere on `PATH` are.
- **The wrapper reveals the interpreter path** to an agent that reads `<data_dir>/bin/orch-agent`. Accepted under the non-goal (hostile agents, `beads-orch-yjj`); the prompt rules and the install check (design Decisions 5 and 9) cover the accidental case.
- **A stale wrapper** (orch reinstalled while running) is rewritten at every `orch run` start; the install check stops the loop after a reinstall anyway.
- `orch.toml` and the result-file fields are unchanged. No ADR-0004 or ADR-0006 boundary changes.
- **Planning follow-ups** (separate tickets; each names its proving test, end-to-end in `tests/test_flow.py` with the fakes for loop behaviour): `agentcli.py` with unit tests for ask/backlog with the variable set, an unknown subcommand, a missing variable and a call from a subdirectory; the wrapper with tests for its existence after `orch run --once`, `--help` listing exactly `ask`, `backlog`, `result`, and a quote in the interpreter path being rejected; `$ORCH` rendering and `sh(scrub=…)` with an environment-dumping fake agent; the refusal guard; `tests/fakes/agent` calling `orch-agent` from `PATH` instead of matching `(\S+ -m beads_orch)` in its prompt; the bundled prompts; `docs/extending.md`; the template `orch.toml` needs no change. Tickets that run subprocesses, change the agent environment, parse agent output or touch the gate are marked `security-sensitive`.
- **Security scope:** this ADR records boundaries only. The threat model and REQ-* are the dependent `role:security-arch` ticket under the capability `agent-confinement`.

## Migration

No `orch.toml` change and no result-file change; nothing is stored that an older version cannot read.

- **Upgrade.** Restart `orch run`; it writes `<data_dir>/bin/orch-agent` on start. A running dispatcher from before the upgrade keeps the old `$ORCH` until restarted.
- **Copied prompts.** Workspaces with prompts copied by `orch prompts --copy` should re-copy or merge the new bundled prompts (result command and run rules). Prompts that are not updated keep working, because `$ORCH ask`/`$ORCH backlog` keep their syntax.
- **Scripts relying on `ORCH_CONFIG` inside agent runs** must switch to `orch-agent` or pass `--config` explicitly.
- **Rollback.** Reinstall the previous version and restart `orch run`. `<data_dir>/bin/` is a plain directory that the old version ignores and that can be deleted.
