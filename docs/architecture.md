# Architecture

## Flow

```mermaid
flowchart LR
    plan["orch plan"] --> SP[system-plan]
    SP --> SA[system-arch] & SSA[system-security-arch]
    SP --> WP["work packages<br/>role:delegate repo:X"]
    WP -->|delegate| EP["epic + role:plan<br/>in repo X"]
    EP --> P[plan] --> I["impl-* / test"]
    I -->|gate green| R["review / security-review"]
    R -->|approved| RM[ready-to-merge] -->|orch approve| M["--no-ff merge"]
    M -->|epic empty| WPD["work package closed"]
```

**One loop iteration** (`loop.run`):
1. Close work packages whose repo epic has no open children.
2. Announce newly ready `human-task` tickets.
3. Pick the first ready ticket (system DB first) whose role belongs to that DB's level and that carries no hold label.  A ticket that is not an epic and has an open descendant (an open issue whose id starts with `<id>.`) is skipped and logged once, so a replanned original waits for its sub-tickets.
4. Call the processor registered for the role's `kind`.

## Modules

| Module | Responsibility |
|---|---|
| `config.py` | find and load `orch.toml`, derived paths, repo helpers, prompt lookup (workspace override → bundled) |
| `util.py` | logging, `sh`, `git`, program resolution (`resolve`) |
| `failures.py` | the single failure classifier: `classify_gate` (env/code), `classify_agent` (tool/agent) and the `do_merge` failure `kind`; stdlib only, used by `gitops`, `agents`, `kinds` |
| `beads.py` | the only caller of `bd`; one database per repo via `BEADS_DIR` |
| `state.py` | dispatcher state, questions (with system mirrors), pending decisions, memories |
| `gitops.py` | worktrees, snapshot, commit conventions, acceptance gate, merge |
| `agents.py` | prompt rendering, ticket context, headless agent runs, result file |
| `kinds.py` | built-in processors: `work`, `review`, `answer`, `plan`, `replan`, `delegate` |
| `hooks.py` | the kind registry, events, plugin loading |
| `notify.py` | ntfy, or a `notify` hook |
| `specs.py` | spec folders: `Spec:` lines, format detection, coverage, per-folder records, delta plans, finishing folders |
| `openspec.py`, `speckit.py` | format adapters: task parsing, titles, the planner's input section (Spec Kit: also the constitution) |
| `archive.py` | the `openspec-archive` kind: archive a finished OpenSpec change with the CLI, without an agent |
| `preflight.py` | start-of-run checks (program resolution, gate-shell working directory) run by `cmd_run`; its shell check is reused by `cmd_approve`; depends on `config`/`util` |
| `loop.py` | the main loop |
| `cli.py` | `orch` commands |
| `agentcli.py` | the `orch-agent` subcommands `ask`, `backlog`, `result`; loads the run's config from `ORCH_AGENT_CONFIG`; delegates to `cli.cmd_ask`/`cmd_backlog` (ADR-0007); free text also from stdin (ADR-0008) |

Dependency direction: `config`/`util` ← `beads` ← `state` ← `gitops` ← `agents` ← `kinds` ← `loop` ← `cli` ← `agentcli`. `hooks` and `notify` sit beside `state`. `failures` sits beside `config`/`util` (stdlib only) and is used by `gitops`, `agents` and `kinds`. `preflight` depends on `config`/`util` and is used by `cli` (`cmd_run` and the `cmd_approve` shell check). `agentcli` is the top of the order: it imports `cli` and `config`, and nothing imports it (it is reached only through the generated `<data_dir>/bin/orch-agent` wrapper as `python -P -m beads_orch.agentcli`, with the running package's import directory pinned as `PYTHONPATH` for that process only and the cwd kept off `sys.path`; ADR-0007, ADR-0009, ADR-0010).

## State

| What | Where |
|---|---|
| Tickets, labels, dependencies | each repo's Beads DB |
| Per-ticket attempts, branch, findings, review mapping, work packages | `.orchestra/state.json` |
| Questions and answers | `.orchestra/questions/<db>__<id>.json` |
| General answers not yet documented | `.orchestra/decisions/<db>.jsonl` |
| Planned spec folders (tasks, base commit, task → ticket) | `specs` in `.orchestra/state.json` |
| Agent logs | `.orchestra/logs/` |
| Per-workspace instance lock | `.orchestra/orch.lock` |

`.orchestra/orch.lock` is an **OS file lock** (`msvcrt.locking` on Windows, `fcntl.flock` on POSIX), held by `orch run` for the whole run and released by the OS on exit (crash or kill); it is never deleted, and a leftover file never blocks a start. The data directory must therefore be on a **local filesystem** — advisory file locks on network shares (NFS, SMB) are not reliable. See ADR-0006 Decision 5 (amended by OpenSpec `os-instance-lock`).

`state.json` can be rebuilt by hand from Beads in an emergency. Losing it loses the attempt counters and the review → ticket mapping, not the work.

## Dispatcher lifecycle

### Start

1. `orch run` acquires the **instance lock** (`<data>/orch.lock`, OS advisory byte-range lock: `msvcrt.locking` on Windows, `fcntl.flock` on POSIX).  If another instance holds the lock the command prints the holder's PID, hostname and start time then exits 2.  The file is never deleted; a leftover file with no OS lock never blocks a start.
2. **Preflight** (`preflight.check`) verifies that every program referenced by configured roles (`bd`, `git`, and each role's agent tool) is on `PATH`, and that the configured gate shell (`[general] gate_shell`, default `bash -lc`) resolves, runs, and honours the subprocess working directory; the resolved shell is logged.  All failures are printed together before exiting 2.
3. Plugins are loaded and git `info/exclude` entries are ensured.
4. **Crash recovery**: the `running` key in `state.json` is inspected.  If it names a ticket whose recorded PID is no longer alive, the ticket is reset to `open` and the marker is removed.  Any other `in_progress` ticket that carries a `role:` label but no hold label is logged as *possibly orphaned* (the recoverable ticket is excluded from this list).

### Graceful shutdown (two-step Ctrl+C, REQ-9)

| Signal | Effect |
|---|---|
| **First** Ctrl+C (SIGINT; also SIGBREAK on Windows) | Sets `stop_requested`, wakes the idle-poll sleep, and logs "stopping after \<ticket\>".  The ticket currently being dispatched runs to completion; its result is saved normally.  `orch` then exits **0**. |
| **Second** Ctrl+C (while a ticket is in progress) | Raises `KeyboardInterrupt` inside the running processor, resets the ticket to `open`, and exits **130**. |

Between tickets the first Ctrl+C takes effect immediately (no ticket is in flight) and `orch` exits 0.

### Crash recovery

If `orch` is killed or crashes mid-ticket, the OS releases the advisory lock automatically (no cleanup required).  The next `orch run` reads the `running` marker from `state.json`, confirms the recorded PID is no longer alive, resets the ticket to `open`, and removes the marker before starting the loop.

### Possibly-orphaned tickets

On start (and via `orch status`) any `in_progress` ticket with a `role:` label and no hold label — other than the ticket just recovered — is reported as *possibly orphaned*.  This can occur when a worktree is deleted by hand or a dispatcher is killed before saving its result.  Inspect them manually; `bd update <id> --status open` returns a ticket to the queue.

## Agent contract

The dispatcher gives an agent:
- a prompt (role prompt + project role notes + ticket context),
- a working directory,
- the environment variables `ORCH_DB`, `ORCH_TICKET`, `BEADS_DIR`, `ORCH_AGENT_CONFIG` and `ORCH_RUN_ID`, with `<data_dir>/bin` (the `orch-agent` wrapper) first on `PATH`. `ORCH_CONFIG` is not passed (see "Agent environment" in [extending.md](extending.md)).

The agent answers with `.orch-result.json` in its working directory. Known fields:
- `status`: `done`, `failed`, `defect`, `approved` or `changes_requested`
- `summary`, `origin`, `created`, `findings`, `defects`, `new_mitigations`, `new_threats`, `requirements`
- for answerers: `option`, `answer`, `general`, `escalate`, `reason`
- for planners with spec input: `spec_tasks_covered`, `spec_tasks_skipped`, `spec_tasks_withdrawn` (delta plans)

Anything else is ignored. A missing or unparsable file counts as a failed run.

### After the run

After every run (exit, timeout or interrupt) orch ends the agent's process group (POSIX) or process tree (Windows). On Linux it also ends processes that detached from the group, for example a background dispatcher: it scans `/proc/<pid>/environ` of the user's own processes for the exact entry `ORCH_RUN_ID=<run id>`. Each match gets SIGTERM, and SIGKILL after 5 s if it is still alive. Every process is logged with the ticket, PID and the first 200 characters of its command line, and the ticket's history gets a summary.

Limits: on macOS and Windows only the agent's process group/tree is ended, because there is no environment scan. On Linux, a process started with a cleared environment escapes the scan. OS-level isolation is tracked in beads-orch-yjj.

The order after every run is: end leftover processes, restore the ticket, check the install, then read the result file.

**Ticket lifecycle guard.** Before the run orch snapshots the run's ticket. Afterwards it compares the guarded fields with the snapshot and restores any change: `status`, `assignee` and the orch-owned labels `role:*`, `awaiting-review`, `ready-to-merge`, `needs-human` and `awaiting-repo`. Other labels are not guarded. Replan runs are the exception: they keep their `role:*` changes, because a replan legitimately re-routes the ticket. Only the run's own ticket is guarded; other tickets are not. A reopen leaves a `Reopened` event in Beads, which stays there after the restore. Every restore is logged and recorded in the ticket's history. Agents that claim or close their ticket usually do so because of the Beads session hook (`bd prime`) or the Beads block in `AGENTS.md`, which tell them to claim and close work.

`orch pending` and `orch status` also list closed tickets that still carry `ready-to-merge` or `awaiting-review`, i.e. closed tickets with unmerged work.

## Failure classification

Every failure is classified by `failures.py` — the single point of truth — into a *kind* that determines the recovery path.

### Attempt gate and merge gate

- The **attempt gate** runs after a work run (unless the role has `run_tests = false`). It runs the
  ticket's `TEST:` line, else the repo's `test_command`.
- The **merge gate** (`do_merge`) runs the repo's `test_command`. The `TEST:` line is used only
  when `test_command` is empty; with both empty there is no gate.
- The repo's `gate_setup`, if set, is composed before either command and runs in the same shell
  (ADR-0011). Both gates run in the ticket's worktree.

### Gate failures (`classify_gate`)

The acceptance gate produces two kinds:

| Kind | Trigger | Treatment |
|---|---|---|
| `env` | Exit code 126/127; or a `<shell>: …: No such file or directory / command not found / Permission denied` first output line, where `<shell>` is the basename of the configured gate shell (default `bash`); or a failing `gate_setup` (cause `gate setup failed (exit N)`) | `needs-human` added; status kept `open`; **no attempt counted** |
| `code` | Any other non-zero exit | Counted as an attempt; normal replan/escalation path |

### Agent failures (`classify_agent`)

| Kind | Trigger | Treatment |
|---|---|---|
| `tool` | `OSError` launching the agent (command missing), or fast exit (< 60 s) with a usage-error message in stderr | `needs-human` added; status kept `open`; **no attempt counted** |
| `agent` | Any other failure, missing result file, or timeout | Counted as an attempt; normal replan/escalation path |

### Merge failures (`do_merge`)

`orch approve` merges the base branch into the feature branch, runs the repo's full gate (see above), then merges into the base branch.  Failures have six kinds:

| Kind | Trigger | Treatment |
|---|---|---|
| `children` | The ticket has open sub-tickets (checked first, before the worktree, base sync and gate) | `ready-to-merge` kept; `needs-human` added; **no attempt counted** |
| `conflict` | Merging the base branch into the feature branch produces a conflict | Ticket sent back to `open` for rework |
| `gate` | Gate fails after base merge (`code` failure) | Ticket sent back to `open` for rework |
| `env` | Gate fails after base merge (`env` failure) | `ready-to-merge` kept; `needs-human` added |
| `checkout` | Main worktree is on the wrong branch or has uncommitted changes | `ready-to-merge` kept; `needs-human` added |
| `merge` | `git merge --no-ff` itself fails | Ticket sent back to `open` for rework |

### Human retry

For `env`, `checkout` and `children` merge faults the ticket stays `ready-to-merge` so no agent work is lost.  The dispatcher adds `needs-human` and sends a notification.  A human fixes the environment, resolves the checkout state or closes the open sub-tickets, **removes `needs-human`**, and re-runs `orch approve <ticket-id>` to retry the merge.

## Security model

See [security/threat-model.md](security/threat-model.md). In short:
- **Trusted:** `orch.toml` and plugins (the operator's).
- **Partly trusted:** prompts and role notes, which are reviewed in their repos.
- **Untrusted:** agent output, ticket text written by agents, memories, and everything agents read.
- **Accepted risk and deployment assumption:** a ticket's `TEST:` line runs via the configured gate shell (`[general] gate_shell`, default `bash -lc`) in the ticket's worktree with the dispatcher's rights, and the dispatcher is assumed to run in a container or VM with only the workspace mounted. Workspace owners find both, plus "keep `[workspace] root` relative" and "local filesystem only", in the README section [Security assumptions](../README.md#security-assumptions).
- **Scrubbed agent environment (ADR-0007):** agents run without `ORCH_CONFIG`, `VIRTUAL_ENV`, `PYTHONHOME`, `PYTHONPATH` and orch's scripts directory on `PATH`; they call back only through the `orch-agent` wrapper.
- **Refusal guard (ADR-0007):** inside an agent run, the dispatcher commands `run`, `plan`, `approve`, `answer` and `notify` refuse to act when the resolved config path is the run's own `orch.toml`.

**Agent tools as `.cmd`/`.bat` shims (Windows):** When an agent tool's `cmd[0]` resolves via
`shutil.which` to a `.cmd` or `.bat` file, the untrusted prompt text reaches the shim through
cmd.exe batch-argument rules, enabling argument injection. `preflight.check` logs a warning when
this is detected (not a failure); the recommended mitigation is to configure a native executable
instead. Residual protection: Python 3.11.9+/3.12.3+ rejects unsafe arguments to batch files
(`subprocess` raises `ValueError`). See R-3 in
[security/threat-model.md](security/threat-model.md).
