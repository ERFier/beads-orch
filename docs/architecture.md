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

**Single-repo mode** (ADR-0014). A workspace is in single-repo mode when the repo named by `[workspace] system_repo` has `level = "repo"` (the default); there is no extra key. Otherwise it is in multi-repo mode, and the flow diagram above (`system-plan`, work packages, `delegate`) and the system roles (`system-plan`, `system-arch`, `system-security-arch`, `answer-system`, `system-spec-archive`, `delegate`) apply to multi-repo mode only.
- **Routing:** every level decision asks `config.is_system_level(db)`, never `db == C.system`. In single-repo mode `orch plan` and the plans for new security measures get `role:plan` instead of `role:system-plan`; a threat marked `"system": true` goes to the same repo with `role:security-arch`; a question with `--answerer system` or `opus` gets `role:answer-opus` and no mirror; a decision ticket gets `role:arch`. Delegation and the `reference = "system"` snapshot do not apply. The identity uses of the system repo stay: its DB comes first, its decisions are headed "System decisions", and the `$SYSTEM_*` / `$SYS_*` placeholders name it.
- **Validation:** a system repo with `level = "repo"` next to other repos is a `ConfigError`: `orch` exits 2 at start, and a reload logs `config reload failed` and keeps the previous configuration.
- **Legacy overrides:** repo-level overrides of the system roles (the former `orch init` workaround) keep working, and tickets already labelled with them still dispatch; the overrides can be removed.
- **Switching modes:** before a running workspace changes between single- and multi-repo mode, drain open questions and delegated work packages, or restart orch.

## A ticket's life

The rule: **orch's deterministic Python runs every gate, decides pass or fail, commits and merges.** Agents (models) write code, tests and review verdicts. They run tests only because their prompts say so, and orch never relies on those runs: it re-runs the gate itself and reads only its exit status. The table follows one implementation ticket (kind `work`) from dispatch to merge.

| Step | Who | What | Tests |
|---|---|---|---|
| 1. Dispatch | orch (Python): `loop.run`, `kinds.process_work` | Picks the ticket, sets it `in_progress`, creates or reuses its worktree and merges the base branch into the feature branch (a conflict goes to the agent as a finding). `kinds.pick_tool` chooses the tool from the role's `tools`; a different tool than the ticket's last one is a switch: a fresh run in the same worktree, logged `<tid>: switching <old> → <new>`, no attempt counted | none |
| 2. Implement | agent (model): the role's `worker.md` or `tester.md` | Writes code and tests, answers with `.orch-result.json` ([Agent contract](#agent-contract)). A run that ended too early or left an unreadable result is continued once before the attempt counts ([Agent failures](#agent-failures-classify_agent)) | The prompt tells it to run the ticket's `TEST:` line and fix failures; the repo's `AGENTS.md` (must-do 2) asks for the full gate when run interactively. orch ignores these runs |
| 3. Attempt gate | orch (Python): `gitops.run_gate` | Runs the gate in the worktree through the gate shell, `gate_setup` first | `TEST:` line, else `attempt_test_command`, else `test_command`; skipped when the tree and command already passed; one rerun with `gate_rerun`. A `code` failure counts an attempt and reopens the ticket; an `env` failure adds `needs-human`. See [Attempt gate and merge gate](#attempt-gate-and-merge-gate), [Gate reuse](#gate-reuse), [Gate rerun and flaky tests](#gate-rerun-and-flaky-tests) and [Failure classification](#failure-classification) |
| 4. Commit and review ticket | orch (Python): `gitops.commit_all`, `kinds.process_work` | Commits with the project's commit conventions and creates the review ticket (`review_role`; `security_review_role` for `security-sensitive` tickets). Without a `review_role` it goes straight to step 6 | none |
| 5. Review | agent (model): `reviewer.md` or `security-review.md` | Reviews the diff and answers `approved` or `changes_requested`. Afterwards orch resets the worktree (`git reset --hard`, `git clean -fd`): reviewers never change code | None required: the prompt hands the reviewer `$GATE_RESULT` (the outcome of step 3) and says not to rerun the full suite; single tests only as evidence for a finding |
| 6. Approval | orch (Python): `gitops.merge_or_hold`, `cli.cmd_approve` | `approved`: with `require_approval = false` merges right away, else adds `ready-to-merge` and waits for the human's `orch approve`. Both paths call the same `do_merge` | none |
| 7. Merge | orch (Python): `gitops.do_merge` | Checks for open sub-tickets, merges the base branch into the feature branch again, runs the merge gate, checks the main checkout, runs `git merge --no-ff`, closes the ticket and removes the worktree. Failure kinds and their treatment: [Merge failures](#merge-failures-do_merge) | Merge gate: `test_command`, else the `TEST:` line; skipped when the exact tree already passed |

Notes:

- **No tests, no review.** A role with `run_tests = false` skips step 3 (`$GATE_RESULT` then says no gate ran) and, when `review_role` is empty, step 5. Only the merge gate of step 7 runs.
- **Tester `defect`.** When the tester's tests expose a bug in production code it answers `defect`. orch commits the tests, creates a `Fix defect found by <ticket>` ticket for `impl-complex` and makes the tester ticket depend on it. The tests stay and the fix must make them pass; the tester ticket then continues with a "Complete tests after defect fix" commit.
- **`changes_requested`.** The findings go back to the implementer's ticket, which is reopened for another round of steps 2 to 5. After `max_review_rounds` the ticket escalates to the role's `escalate_to`, or to `needs-human` when there is none.
- **No gate for other kinds.** `plan`, `replan`, `answer` and `delegate` tickets run no gate and no review; they create tickets or answers instead of code.
- **Dispatch loop.** `orch run` repeats this for every ready ticket; see [Dispatcher lifecycle](#dispatcher-lifecycle).

### How often the full suite runs

For an implementation ticket without findings the full suite runs at most twice, both times by orch:

1. the attempt gate (step 3), which runs the full suite only when no narrower `TEST:` line or `attempt_test_command` applies;
2. the merge gate (step 7) with `test_command`, which is skipped when the worktree tree and the command match a passed gate.

The agent's own runs in step 2 come on top of that, and reviewers run nothing in full. Every extra attempt or review round repeats step 3, and a merge after a changed base repeats step 7. What changes the count:

- `attempt_test_command` (per repo): a cheaper attempt gate, so the full suite runs at the merge gate only. The merge gate is never narrowed.
- `reuse_gate_results` (per repo, default `true`): `false` always runs the gate, even for an unchanged tree.
- `gate_rerun` (per repo): reruns a failed gate once, with a command meant to rerun only what failed; empty means no rerun.
- `$GATE_RESULT`: spares the reviewer a third full run.

Details and rationale: [ADR-0011](adr/0011-gate-setup-and-gate-shell.md) and [ADR-0013](adr/0013-gate-stages-reuse-and-rerun.md).

## Modules

| Module | Responsibility |
|---|---|
| `config.py` | find and load `orch.toml`, derived paths, repo helpers, prompt lookup (workspace override → bundled) |
| `util.py` | logging, `sh`, `git`, program resolution (`resolve`) |
| `failures.py` | the single failure classifier: `classify_gate` (env/code), `classify_agent` (protocol/quota/network/tool/unfinished/agent) and the `do_merge` failure `kind`; stdlib only, used by `gitops`, `agents`, `kinds` |
| `beads.py` | the only caller of `bd`; one database per repo via `BEADS_DIR` |
| `state.py` | dispatcher state, questions (with system mirrors), pending decisions, memories |
| `gitops.py` | worktrees, snapshot, commit conventions, acceptance gate, merge |
| `agents.py` | prompt rendering, ticket context, headless agent runs, result file |
| `kinds.py` | built-in processors: `work`, `review`, `answer`, `plan`, `replan`, `delegate` |
| `hooks.py` | the kind registry, the strategy registry, events (including `gate_flaky`), plugin loading |
| `strategies.py` | the agent strategies `generic`, `claude-code` and `codex`, `Failure`, `parse_reset`, `provider_of`, `family_of`, `validate_strategies`; registry in `hooks.STRATEGIES` |
| `notify.py` | ntfy, or a `notify` hook |
| `specs.py` | spec folders: `Spec:` lines, format detection, coverage, per-folder records, delta plans, finishing folders |
| `openspec.py`, `speckit.py` | format adapters: task parsing, titles, the planner's input section (Spec Kit: also the constitution) |
| `archive.py` | the `openspec-archive` kind: archive a finished OpenSpec change with the CLI, without an agent |
| `preflight.py` | start-of-run checks (program resolution, gate-shell working directory) run by `cmd_run`; its shell check is reused by `cmd_approve`; depends on `config`/`util` |
| `loop.py` | the main loop |
| `cli.py` | `orch` commands |
| `agentcli.py` | the `orch-agent` subcommands `ask`, `backlog`, `result`; loads the run's config from `ORCH_AGENT_CONFIG`; delegates to `cli.cmd_ask`/`cmd_backlog` (ADR-0007); free text also from stdin (ADR-0008) |

Dependency direction: `config`/`util` ← `beads` ← `state` ← `gitops` ← `agents` ← `kinds` ← `loop` ← `cli` ← `agentcli`. `hooks` and `notify` sit beside `state`. `strategies` sits beside `hooks` and is used by `agents`, `kinds`, `loop` and `cli`. `failures` sits beside `config`/`util` (stdlib only) and is used by `gitops`, `agents` and `kinds`. `preflight` depends on `config`/`util` and is used by `cli` (`cmd_run` and the `cmd_approve` shell check). `agentcli` is the top of the order: it imports `cli` and `config`, and nothing imports it (it is reached only through the generated `<data_dir>/bin/orch-agent` wrapper as `python -P -m beads_orch.agentcli`, with the running package's import directory pinned as `PYTHONPATH` for that process only and the cwd kept off `sys.path`; ADR-0007, ADR-0009, ADR-0010).

## State

| What | Where |
|---|---|
| Tickets, labels, dependencies | each repo's Beads DB |
| Per-ticket attempts, branch, findings, review mapping, work packages | `.orchestra/state.json` |
| Questions and answers | `.orchestra/questions/<db>__<id>.json` |
| General answers not yet documented | `.orchestra/decisions/<db>.jsonl` |
| Planned spec folders (tasks, base commit, task → ticket) | `specs` in `.orchestra/state.json` |
| Provider pauses (class, end time, detail, network step) | `s["paused"]` in `.orchestra/state.json` |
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
- the environment variables `ORCH_DB`, `ORCH_TICKET`, `BEADS_DIR`, `ORCH_AGENT_CONFIG`, `ORCH_RUN_ID` and `ORCH_RESULT_FILE` (the absolute path of the result file orch reads, where `orch-agent result` writes), with `<data_dir>/bin` (the `orch-agent` wrapper) first on `PATH`. `ORCH_CONFIG` is not passed (see "Agent environment" in [extending.md](extending.md)).
- a session id: each run gets one. Tools with the `claude-code` strategy (the default for a `claude` program; `agent = "generic"` opts out) get `--session-id <uuid>` on the command and `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` in the environment. Strategy variables cannot override `ORCH_*`, `BEADS_DIR`, `PATH` or the scrubbed names.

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
  ticket's `TEST:` line, else the repo's `attempt_test_command`, else the repo's `test_command`;
  with all three empty there is no gate.
- The **merge gate** (`do_merge`) runs the repo's `test_command`. The `TEST:` line is used only
  when `test_command` is empty; with both empty there is no gate. `attempt_test_command` never
  narrows the merge gate.
- The repo's `gate_setup`, if set, is composed before either command and runs in the same shell
  (ADR-0011). Both gates run in the ticket's worktree.
- Either gate may be skipped by gate reuse (below). This amends ADR-0011 Decision 4; see
  [ADR-0013](adr/0013-gate-stages-reuse-and-rerun.md).

### Gate reuse

Per ticket, `state.json` keeps two optional fields:

- `gate_ok`, the last gate that passed **without** a rerun: `tree` (git tree id of the checked
  code), `fingerprint` (SHA-256 of `[*gate_shell, gate_setup, command]`), `command`, `commit` and
  `rerun` (always `false` in a written record). `run_gate` writes it after a green run without
  rerun. At an attempt the commit is filled right after `commit_all`; at merge it is the
  worktree `HEAD`.
- `last_gate`, written on every attempt-gate outcome (also a skip, a rerun pass, and a role with
  `run_tests = false`): `command` (empty when no gate ran), `commit` (empty when the gate failed),
  `passed` and `rerun`.

Before a gate runs, `run_gate` computes the worktree tree id (`git add -A`, then
`git write-tree`). When the tree and the fingerprint equal those of `gate_ok`, the gate is skipped
and logged as `<tid>: gate skipped, passed on <commit> with the same tree and command`; it counts
as passed. This is how a merge retried after a `checkout` fault does not run the full suite again.
A missing or malformed record, or a failing tree computation, means "no match": the gate runs. A
failed gate leaves an older record in place. The per-repo switch `reuse_gate_results` (default
`true`) turns the skip off; the record is still written.

Why skipping is safe: the tree id covers every tracked and every untracked, non-ignored file the
gate can read, and the fingerprint covers everything orch passes to the shell. What neither covers
(venv, installed tools, network, git-ignored files) is environment, which the gate already treats
as such. `state.json` lives in `.orchestra/` of the system repo and only orch writes it; agents
have no orch command that writes ticket state.

Reviewers get the outcome as `$GATE_RESULT` in the review prompt, built from `last_gate`
(passed on `<commit[:7]>`, passed on rerun, or no gate ran), and no longer rerun the full gate.

### Gate rerun and flaky tests

A failed gate is rerun once when all of these hold: the first run exited non-zero, it did not time
out, the gate setup did not fail, `classify_gate` says `code`, and the repo's `gate_rerun` is
non-empty. The rerun runs `gate_rerun` (after `gate_setup`) in the same worktree with the same
timeout. orch reads only exit statuses (REQ-6) and never parses test ids; the operator writes the
command that reruns what failed.

- **Rerun passes:** the gate counts as passed (no attempt counted, nothing sent back), but no
  `gate_ok` is written, so the next gate on the same tree runs again. orch logs
  `<tid>: gate flaky — failed, passed on rerun (<command>)`, emits the `gate_flaky` event
  (`db`, `ticket`, `command`, `output`) and records the pass in the one open backlog ticket
  `Flaky tests in the <db> gate` (P3, bug, label `backlog`): it is created when absent, and each
  flaky pass appends an entry with `bd update --append-notes`. A failure to record is logged
  (`could not record flaky gate`) and never changes the outcome.
- **Rerun fails:** the reason holds both output tails and `Rerun failed (<gate_rerun>)`; a rerun
  that times out says `Rerun timed out (<gate_rerun>)`; a rerun environment or setup failure is
  `env`, as for a first run.

### Gate failures (`classify_gate`)

The acceptance gate produces two kinds:

| Kind | Trigger | Treatment |
|---|---|---|
| `env` | Exit code 126/127; or a `<shell>: …: No such file or directory / command not found / Permission denied` first output line, where `<shell>` is the basename of the configured gate shell (default `bash`); or a failing `gate_setup` (cause `gate setup failed (exit N)`) | `needs-human` added; status kept `open`; **no attempt counted** |
| `code` | Any other non-zero exit | Counted as an attempt; normal replan/escalation path |

### Agent failures (`classify_agent`)

A run without a readable result file is classified in this order (ADR-0015 Decision 1); the first
matching step wins:

1. A readable result file: used as is, nothing is classified.
2. An unreadable result file: `protocol`.
3. The tool's strategy recognises a limit or connection message: `quota` or `network`.
4. `OSError` launching the agent, or a usage error as before: `tool`.
5. No result file and an open question for the ticket: `agent`; the question takes over.
6. No result file and either exit 0, or a timeout with a changed worktree: `unfinished`.
7. Otherwise: `agent`.

| Class | Trigger | Treatment |
|---|---|---|
| `protocol` | The result file exists but cannot be read (not JSON, wrong shape) | One free rerun that asks the agent to write the result again (`REPAIR_MSG`); the second outcome counts |
| `quota`, `network` | The `claude-code` strategy matches its limit or connection message on the only non-empty line of standard output | Pauses the provider, see Provider pauses; no attempt counted |
| `tool` | `OSError` launching the agent (command missing), or fast exit (< 60 s) with a usage-error message in stderr | `needs-human` added; status kept `open`; **no attempt counted** |
| `unfinished` | No result file, and the run exited 0, or timed out with uncommitted changes in the ticket worktree | One free rerun that asks the agent to finish (`CONTINUE_MSG`); the second outcome counts |
| `agent` | Any other failure, missing result file, or timeout | Counted as an attempt; normal replan/escalation path |

**Free rerun.** For `protocol` and `unfinished`, `run_agent` runs the agent once more at once, in
the same call and the same worktree. A tool with a session-capable strategy (`claude-code`)
resumes its session with the fixed message; a `generic` tool gets a fresh run with its original
prompt plus a `## Previous run` section. There is one free rerun per call, and the second run's
outcome counts whatever its class, so only a repeat is a failed attempt. `timeout_s` applies to
each actual run, so one call may last up to `2 × timeout_s`. The rerun writes its own log file,
`{db}__{tid}__{tool}__{ts}__rerun.log`.

### Provider pauses

A `quota` or `network` failure (ADR-0015 Decision 4) pauses the **provider** of the tool that
failed, not just the ticket; every tool with the same `provider` pauses together. The pause is an
entry in `s["paused"]` keyed by provider, holding the class, the end time, a detail line and, for
`network`, the step.

- **`quota`**: the pause lasts until the reset time the message names, capped at 8 days. If the
  message has no usable reset time, or the zone cannot be resolved, the pause is 1 hour.
- **`network`**: the pause steps up with each consecutive failure: 1, 2, 5, then 15 minutes (the
  last step repeats). A run with a readable result clears the provider's entry and so resets the
  steps.
- **No attempt is counted.** The ticket stays `open` and is simply not picked while its provider is
  paused; tickets of other providers, and merges, continue. A role with several `tools` waits only
  when every listed tool's provider is paused (otherwise `kinds.pick_tool` takes the first usable
  tool); the loop then logs `waiting for <p1> until <HH:MM>, <p2> until <HH:MM>`.
- **End:** the pause ends when it expires (the loop marks the entry expired and emits
  `provider_resumed`) or when the operator runs `orch unpause [<provider>]`. `orch status` lists
  active pauses under `Paused providers:`.
- **Hooks:** `provider_paused` and `provider_resumed`, see [extending](extending.md#hooks).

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
- **Strategy matching (ADR-0015):** agent output is matched only by built-in strategies, on fixed positions with anchored patterns of observed messages (`claude-code`: the sole non-empty stdout line). Matched text is data only: it is never executed or used as an argument.
- **Codex tools (ADR-0016):** the template runs `codex exec --dangerously-bypass-approvals-and-sandbox`, so codex has no OS sandbox of its own and the same isolation as the Claude tools: the worktree, the scrubbed environment and the container or VM the dispatcher runs in.
- **Scrubbed agent environment (ADR-0007):** agents run without `ORCH_CONFIG`, `VIRTUAL_ENV`, `PYTHONHOME`, `PYTHONPATH` and orch's scripts directory on `PATH`; they call back only through the `orch-agent` wrapper.
- **Refusal guard (ADR-0007):** inside an agent run, the dispatcher commands `run`, `plan`, `approve`, `answer` and `notify` refuse to act when the resolved config path is the run's own `orch.toml`.

**Agent tools as `.cmd`/`.bat` shims (Windows):** When an agent tool's `cmd[0]` resolves via
`shutil.which` to a `.cmd` or `.bat` file, the untrusted prompt text reaches the shim through
cmd.exe batch-argument rules, enabling argument injection. `preflight.check` logs a warning when
this is detected (not a failure); the recommended mitigation is to configure a native executable
instead. Residual protection: Python 3.11.9+/3.12.3+ rejects unsafe arguments to batch files
(`subprocess` raises `ValueError`). See R-3 in
[security/threat-model.md](security/threat-model.md).
