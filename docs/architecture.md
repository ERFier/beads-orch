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

## Security model

See [security/threat-model.md](security/threat-model.md). In short:
- **Trusted:** `orch.toml` and plugins (the operator's).
- **Partly trusted:** prompts and role notes, which are reviewed in their repos.
- **Untrusted:** agent output, ticket text written by agents, memories, and everything agents read.
