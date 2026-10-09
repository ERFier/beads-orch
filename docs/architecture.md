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
3. Pick the first ready ticket (system DB first) whose role belongs to that DB's level and that carries no hold label.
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

Dependency direction: `config`/`util` ← `beads` ← `state` ← `gitops` ← `agents` ← `kinds` ← `loop` ← `cli`. `hooks` and `notify` sit beside `state`. `failures` sits beside `config`/`util` (stdlib only) and is used by `gitops`, `agents` and `kinds`. `preflight` depends on `config`/`util` and is used by `cli` (`cmd_run` and the `cmd_approve` shell check).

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

## Agent contract

The dispatcher gives an agent:
- a prompt (role prompt + project role notes + ticket context),
- a working directory,
- the environment variables `ORCH_DB`, `ORCH_TICKET`, `ORCH_CONFIG` and `BEADS_DIR`.

The agent answers with `.orch-result.json` in its working directory. Known fields:
- `status`: `done`, `failed`, `defect`, `approved` or `changes_requested`
- `summary`, `origin`, `created`, `findings`, `defects`, `new_mitigations`, `new_threats`, `requirements`
- for answerers: `option`, `answer`, `general`, `escalate`, `reason`
- for planners with spec input: `spec_tasks_covered`, `spec_tasks_skipped`, `spec_tasks_withdrawn` (delta plans)

Anything else is ignored. A missing or unparsable file counts as a failed run.

## Failure classification

Every failure is classified by `failures.py` — the single point of truth — into a *kind* that determines the recovery path.

### Gate failures (`classify_gate`)

The acceptance gate produces two kinds:

| Kind | Trigger | Treatment |
|---|---|---|
| `env` | Exit code 126/127; or a `bash: …: No such file or directory / command not found / Permission denied` first output line | `needs-human` added; status kept `open`; **no attempt counted** |
| `code` | Any other non-zero exit | Counted as an attempt; normal replan/escalation path |

### Agent failures (`classify_agent`)

| Kind | Trigger | Treatment |
|---|---|---|
| `tool` | `OSError` launching the agent (command missing), or fast exit (< 60 s) with a usage-error message in stderr | `needs-human` added; status kept `open`; **no attempt counted** |
| `agent` | Any other failure, missing result file, or timeout | Counted as an attempt; normal replan/escalation path |

### Merge failures (`do_merge`)

`orch approve` merges the base branch into the feature branch, re-runs the gate, then merges into the base branch.  Failures have five kinds:

| Kind | Trigger | Treatment |
|---|---|---|
| `conflict` | Merging the base branch into the feature branch produces a conflict | Ticket sent back to `open` for rework |
| `gate` | Gate fails after base merge (`code` failure) | Ticket sent back to `open` for rework |
| `env` | Gate fails after base merge (`env` failure) | `ready-to-merge` kept; `needs-human` added |
| `checkout` | Main worktree is on the wrong branch or has uncommitted changes | `ready-to-merge` kept; `needs-human` added |
| `merge` | `git merge --no-ff` itself fails | Ticket sent back to `open` for rework |

### Human retry

For `env` and `checkout` merge faults the ticket stays `ready-to-merge` so no agent work is lost.  The dispatcher adds `needs-human` and sends a notification.  A human fixes the environment or resolves the checkout state, **removes `needs-human`**, and re-runs `orch approve <ticket-id>` to retry the merge.

## Security model

See [security/threat-model.md](security/threat-model.md). In short:
- **Trusted:** `orch.toml` and plugins (the operator's).
- **Partly trusted:** prompts and role notes, which are reviewed in their repos.
- **Untrusted:** agent output, ticket text written by agents, memories, and everything agents read.

**Agent tools as `.cmd`/`.bat` shims (Windows):** When an agent tool's `cmd[0]` resolves via
`shutil.which` to a `.cmd` or `.bat` file, the untrusted prompt text reaches the shim through
cmd.exe batch-argument rules, enabling argument injection. `preflight.check` logs a warning when
this is detected (not a failure); the recommended mitigation is to configure a native executable
instead. Residual protection: Python 3.11.9+/3.12.3+ rejects unsafe arguments to batch files
(`subprocess` raises `ValueError`). See R-3 in
[security/threat-model.md](security/threat-model.md).
