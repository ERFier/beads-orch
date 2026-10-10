# Design

## Context

- **`$ORCH`.** `config.py` sets `C.orch_cmd = f"{sys.executable} -m beads_orch"`, and `agents.render` puts it into every prompt as `$ORCH`. The fake agent (`tests/fakes/agent`) finds orch by matching `(\S+ -m beads_orch)` in its prompt.
- **Agent environment.** `agents.run_agent` calls `util.sh(..., extra_env=bd_env(db) | {ORCH_DB, ORCH_TICKET, ORCH_CONFIG})`. `util.sh` starts from `os.environ.copy()`, so agents inherit everything orch has, including an activated venv's `PATH`, `VIRTUAL_ENV` and `PYTHONPATH`. `config.find_config` prefers `$ORCH_CONFIG` over the working directory, so any `orch` an agent starts targets the real workspace.
- **`orch ask` and `orch backlog`.** Both live in `cli.py` (`cmd_ask`, `cmd_backlog`) and find the database through `agent_db` (`--db`, `$ORCH_DB`, or the ticket id).
- **Result file.** `run_agent` reads `.orch-result.json` with `json.loads`. It maps `FileNotFoundError` and `JSONDecodeError` both to `res=None`, so the parser error is lost. `process_work` then calls `fail(..., res.get("summary", "agent run failed"))`.
- **Ticket status.** `process_work` and `process_review` set the run's ticket to `in_progress` before `run_agent`. Nothing looks at the ticket again until the result is processed. `cmd_pending` and `cmd_status` only read `open_issues`, which drops closed tickets.
- **Loop stop.** `loop.run` stops after the current ticket when `stop_requested` is set (ADR-0006, Decision 5). Exceptions from a kind processor other than `KeyboardInterrupt` and `CalledProcessError` propagate.
- **Fakes.** The Python fake `bd` and the Go fake `bd` (committed binaries plus a source hash, ADR-0005) support only the flags orch uses today. They implement no `--assignee`, no `--claim`, no `reopen` and no `list --all`.

## Goals / Non-Goals

**Goals:**
- Prevent the observed incidents: reinstalling orch, a second dispatcher, a closed ticket, an invalid result, a background wait, a process left running after the run. Where an incident cannot be prevented, detect it right after the run.
- Keep custom prompts, `orch.toml` and the result-file fields working without edits.

**Non-Goals:**
- Protection against a deliberately hostile agent. The agent runs with the operator's privileges. It can still find orch's interpreter on disk or unset a variable. OS isolation is `beads-orch-yjj`.
- Retrying or reclassifying failed runs, such as a repair run for an invalid result or resuming an unfinished run. That is `beads-orch-w0w`. This change only names the failure precisely.
- The gate's environment. The gate keeps inheriting orch's environment until `beads-orch-edl` gives it its own setup.

## Decisions

### 1. `orch-agent` is a generated wrapper in the data directory, not a console script

orch writes `<data_dir>/bin/orch-agent` at the start of `orch run` and prepends that directory to the agent's `PATH`. On Windows it also writes `orch-agent.cmd`. The wrapper `exec`s `<sys.executable> -m beads_orch.agentcli "$@"`.

- **Why not a `[project.scripts]` entry point?** The entry point would live in orch's scripts directory, which Decision 3 removes from the agent's `PATH`. With pipx, that directory is not on `PATH` at all. The wrapper works for every install method.
- **Why not an absolute path in the prompt?** It reveals the venv again, which caused the original incident.
- The wrapper contains the interpreter path, and an agent that reads the file can see it. That is acceptable under the non-goal above. The prompt rule and the install check (Decision 5) cover the accidental case.
- The wrapper is written with a fixed template. The path is quoted for `sh` with single quotes; a path containing a single quote is rejected at startup. On Windows the path is enclosed in double quotes; a path containing `"` or `%` is rejected. Ticket text never reaches the wrapper.
- `$ORCH` renders as plain `orch-agent`.

### 2. `orch-agent` finds its run through `ORCH_AGENT_CONFIG`

orch passes `ORCH_AGENT_CONFIG=<resolved path of the run's orch.toml>` together with `ORCH_DB` and `ORCH_TICKET`. Only `beads_orch.agentcli` reads `ORCH_AGENT_CONFIG`; `config.find_config` keeps ignoring it.

- `agentcli` loads that config and then calls the existing `cmd_ask` and `cmd_backlog`, so the behaviour is shared and not copied.
- `orch-agent result` writes into the current working directory's git top level, where the run's result file lives. It falls back to the current directory when that is not a git directory. This lets it run from subdirectories of the worktree.
- **Alternative rejected:** a per-run binding file. It adds state to clean up and gains nothing over environment variables orch already sets per run.

### 3. Agent environment: scrub by name, keep everything else

`util.sh` gets an optional `scrub` parameter. `run_agent` passes it; the gate and `bd` calls do not.

- When set, `sh` removes `ORCH_CONFIG`, `VIRTUAL_ENV`, `PYTHONHOME` and `PYTHONPATH`.
- It also drops every `PATH` entry that resolves to `sysconfig.get_path("scripts")` of the running interpreter, or to `$VIRTUAL_ENV/bin` (`Scripts` on Windows).
- It then prepends `<data_dir>/bin`.

A blocklist keeps tools, credentials and proxies the agent CLI needs. An allowlist would break agent tools in unpredictable ways.

### 4. Refusal guard keyed on the resolved config path

In `cli.main`, after `find_config`, a set of commands is refused: `run`, `plan`, `approve`, `answer`, `notify` and `spec`.

- **When:** `ORCH_AGENT_CONFIG` is set and the resolved config path is the same file (`os.path.samefile`).
- **Effect:** the command exits with status 2 and a fixed message.
- **Why the same file and not "any `orch` inside an agent run":** this repo's own tests start `python -m beads_orch run` in temp workspaces from inside agent runs. Refusing those would break every self-hosted agent's test run.
- **What the instance lock adds:** it already prevents a second `orch run` on the same data directory. The guard covers `approve`, `plan` and `answer`, which the lock does not cover, and it gives a clear message instead of a lock error.

### 5. Install fingerprint around each agent run

`agents.install_fingerprint()` returns a hashable summary of orch's install:

- **Installed as a distribution** (`importlib.metadata.distribution("beads-orch")`): its version, its location, the content of `direct_url.json`, and, for a non-editable install, the `(path, size, mtime_ns)` of every file in the `beads_orch` package directory.
- **Editable install:** the metadata only. Merges and the human legitimately change the source tree. The observed incident, `pip install -e <worktree>`, changes `direct_url.json` and is caught.
- **No distribution** (running from `PYTHONPATH`): the package directory's files only.

`run_agent` computes it before and after the run. On a difference it raises `InstallChanged(tid, detail)`, so no result is processed. `loop.run` catches it, sets the ticket back to `open` without counting an attempt, calls `needs_human` naming the ticket and the changed part, sets `stop_requested` and breaks.

**Alternative rejected:** hashing file contents. Stat data is enough to detect a reinstall and costs microseconds. Content hashes of the package would cost a noticeable delay on Windows per run.

### 6. Lifecycle guard inside `run_agent`

`run_agent` gets a keyword `keep_role_labels=False`. Before starting the agent it reads the run's ticket with `issue(db, tid)`. After the run, and before the install check result is acted on, it reads the ticket again and restores the differences:

| Field | How it is restored |
|---|---|
| status | `bd reopen` if the agent closed the ticket, then `bd update --status <old>` |
| assignee | `bd update --assignee <old>` (empty clears) |
| orch-owned labels (`role:*` unless `keep_role_labels`, plus the hold labels) | `label_add` / `label_rm` |

- One log line and one history entry (through a returned `meta["restored"]` that the kind processors append) report the restore.
- `_process_meta` passes `keep_role_labels=True` for replan runs.
- **Why in `run_agent`:** every kind, including plugin kinds, gets the guard without changes.
- The hold-label set moves from `loop.py` to `beads.py`, so `run_agent`, `loop` and `cli` share it.

**Alternative rejected:** disabling the Beads session hook per tool. It depends on each agent CLI and on user configuration orch does not own. It also does not cover the Beads block in a repo's `AGENTS.md`. The guard works regardless of where the instruction came from. The docs mention the hook as the likely source.

### 7. Result command and invalid-result reporting

- `agentcli result` reads stdin when it is not a TTY and no `--status` is given; otherwise it builds `{"status", "summary"?}` from the options.
- It validates with `json.loads`; a `JSONDecodeError` gives `msg`, `lineno`, `colno` and 40 characters around `pos`. It checks that the input is an object with a string `status`.
- It writes `json.dumps(obj, ensure_ascii=False)` to a temp file in the same directory and `os.replace`s it.
- In `run_agent`, `JSONDecodeError` and a non-object result now set `meta["result_error"] = "result file invalid: <msg> (line L column C)"`. `process_work`, `process_review` and `_process_meta` use it in place of the generic reason when the result is missing. The class of the failure is unchanged: it is still an agent failure that counts an attempt until `beads-orch-w0w` adds the protocol class.

### 8. Orphan listing

`beads.closed_with_labels(db, labels)` runs `bd list --all --label-any <labels> --json` and keeps the closed tickets. `cmd_pending` appends those carrying `ready-to-merge` with "(closed — merge with `orch approve` after reopening)". `cmd_status` prints a "Closed with unmerged work" block per database. Both fakes learn `list --all` and `--label-any`.

### 9. Prompts

Every bundled prompt that writes a result replaces its "Write `$RESULT_FILE` …" block with `$ORCH result <<'EOF' … EOF`, keeping the same JSON shape. Each also gets one shared "Run rules" paragraph:

- foreground tests;
- finish only after `$ORCH result` succeeded;
- never claim, close, reopen or relabel `$TICKET` unless this prompt says so;
- never install into or change environments outside the worktree.

The fake agent recognises roles by first lines and headings, which stay unchanged.

### 10. Leftover processes found by a run marker

`run_agent` passes `ORCH_RUN_ID=<uuid4>` in the agent's environment. Descendants inherit it, including across `setsid` and `nohup`. After every run, whether it exited, timed out or was interrupted, `util.end_leftovers(p, run_id)` does two things:

- It kills the agent's process group, as `_kill_tree` already does on timeout, but now always.
- On Linux it also scans `/proc/*/environ` of the user's own processes for `ORCH_RUN_ID=<run_id>`.

Every match gets SIGTERM, then SIGKILL after 5 s. Each one is logged with its PID and the first 200 characters of its `/proc/<pid>/cmdline`, and the list goes into `meta["leftovers"]` for the ticket's history. On macOS and Windows only the group or tree kill applies (`taskkill /T`). The docs state this limit.

The order after a run is: end leftovers, restore the ticket (Decision 6), check the install (Decision 5). That way a leftover process cannot change the ticket or the install after the checks.

**Why a marker in the environment:** the orphan of `beads-orch-782.33` had left the agent's session (its parent was PID 1), so neither a process-group kill nor `taskkill /T` finds such a process.

**Alternatives rejected:**
- cgroups: they need systemd or privileges.
- `PR_SET_CHILD_SUBREAPER`: needs ctypes, works only on Linux, and orch would still have to find the processes.
- Matching command lines such as `beads_orch run`: it can hit the human's own dispatcher.

## Risks / Trade-offs

- [Restoring a closed ticket needs `bd reopen`, which emits a Reopened event in the real Beads history] → Acceptable and even useful as an audit trail. The log line explains it.
- [`bd update --assignee` may refuse to overwrite another actor's live claim] → The agent claims with the operator's own identity, so the claim is not foreign. If `bd` still refuses, orch logs the failure and continues; it never uses `--force`.
- [The fingerprint misses an agent that edits an editable install's source tree in place] → Agents work in worktrees, not in the main checkout. The containers change removes the remaining path.
- [An agent in a self-hosted repo runs `orch run` in its worktree, against the worktree's copy of `orch.toml`] → Not refused, because it is a different file. Its relative paths point inside `.orch-worktrees` and its data directory is separate. The run either fails at config load or acts on a copy. No real repo or state file is reached, except through `BEADS_DIR`, which the inner orch overrides with its own repo paths.
- [A process started with a cleared environment (`env -i`, or a daemon that resets its environment) carries no marker and escapes the Linux scan] → Accepted: the accidental case inherits the environment. Full containment is `beads-orch-yjj`.
- [Reading `/proc/*/environ` of many processes after every run costs time] → Only the user's own processes are read, which is a few hundred files. Processes that vanish or deny access are skipped.
- [The generated wrapper becomes stale when orch is reinstalled while running] → orch rewrites it at every `orch run` start. The install check stops the loop after a reinstall anyway.
- [Custom prompts that hard-code `python -m beads_orch ask`] → They keep working against the same workspace, because `ask` and `backlog` are not refused. They just do not benefit from the hiding. This is called out in the changelog.

## Migration Plan

No configuration change is needed. After upgrading, restart `orch run`; it writes the wrapper on start. Workspaces with copied prompts (`orch prompts --copy`) should re-copy or merge the new run rules; prompts that are not updated keep working. Rollback: reinstall the previous version. Nothing is stored that the old version cannot read.
