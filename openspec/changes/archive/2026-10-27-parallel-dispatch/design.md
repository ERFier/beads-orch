# Design

## Context

- **The loop pass.** `loop.run` reloads `orch.toml` and the machine settings (`schedule.update`), loads the state, expires pauses, computes the dispatch hold, syncs work packages and specs, prunes expedite marks, runs the merge pass `_merge_pending_ready` (unless a profile holds `merges`), the gate-debt check, the approval summary `_summarize_waiting`, rank triggers, `pipeline.tick` (unless held), `read_ready`, `notify_human_tasks`, and finally `next_ticket` and the ticket's processor. Every step runs in the one thread; an agent run or a 13–18 min merge gate blocks everything else.
- **State.** `save_state` already merges per entry: under `state.lock` (an `O_EXCL` file) it re-reads `state.json`, applies only the entries this copy changed since its load (`_State._base`), and writes atomically. Two copies that change different entries do not lose each other's changes (requirement "Concurrent commands do not lose state changes"). The single `running` marker (`db`, `tid`, `pid`, `started`, optionally the merged ticket) drives startup recovery and `orch status`.
- **Snapshots.** `gitops.refresh_snapshot(dbs)` keeps one detached worktree per repo at `<snapshot_root>/<repo>` and resets it (`checkout -f`, `clean -fd`) before planner, architect, reviewer, answerer and system-role runs (`reference_dirs`); the answerer runs with the snapshot as its working directory and its result path. `specs.snapshot_dir` reads change folders from the same path in the loop pass.
- **Branch moves.** Only `merge_into` (from `do_merge`, the change merge, and the pipeline's release step) and `sync_integration` (at worktree creation of a change member and before merges) move branches. `merge_into` is a compare-and-swap; a moved target makes `do_merge` re-run its base check once and then wait (`moved`).
- **Processes.** Agents and gates run through `util.sh(..., group=True)` in their own session; `_kill_tree` stops the group. Each run gets its own temp dir `<temp_root>/<label>-<pid>-<hex>/tmp` (ADR-0042); the startup sweep keeps dirs of a live pid. The current profile comes from `schedule.current()`; gates get `ORCH_GATE_WORKERS` and `nice` from it (ADR-0045).
- **Office hours left three keys to this change** (ADR-0045 Decision 3): `max_parallel`, a memory reserve and a CPU target; they are rejected as unknown profile keys today.
- **User decision of 2026-10-26.** One worker pool inside one `orch run` per workspace; ownership in orch's own state under the state lock. Several orch processes per workspace and claims in Beads are not part of this change.

## Goals / Non-Goals

**Goals:**
- Run several tickets, merges and pipeline steps at once inside one `orch run`, each in its own worktree, without running a ticket twice or reordering merges into one branch.
- Keep the machine inside its limits: a count of jobs and gates from the active profile, a per-tool count, and admission by estimated memory and CPU need.
- Keep today's behaviour exactly when `max_parallel` is 1, which is the default.
- Make shutdown, recovery, restarts and failures correct for several running jobs.

**Non-Goals:**
- Several orch processes on one workspace, claims in Beads (`beads-orch-1t6`, `beads-orch-4bz`).
- Stopping, pausing or re-nicing a running job when resources get tight.
- Limits per model family or provider; number allocation across open branches.

## Decisions

### 1. A scheduler thread and a pool of worker threads

`loop.run` keeps its pass but no longer runs long work itself. The pass becomes the **scheduler**: the reloads, the state load, pause expiry, holds, syncs, expedite pruning, gate debt, rank triggers, `read_ready` and `notify_human_tasks` stay in the scheduler thread; they are short and make only `bd` and `git` calls. Long work becomes **jobs**, each run in a worker thread from a pool of at most `max_parallel` threads:

| Job kind | What it does | Keys it owns |
|---|---|---|
| `merge` | the merges into one target branch of one repo, in today's order of the merge pass | `target:<repo>:<branch>` and each merged ticket while it merges |
| `summary` | the approval summary of `_summarize_waiting` | `summary` |
| `pipeline` | one step of one repo's change pipeline (`pipeline.tick` for that repo) | `pipeline:<repo>` |
| `ticket` | the processor of one ticket (`proc(db, i, role, rc, s)`) | `ticket:<repo>:<id>` |

In each pass the scheduler offers jobs in today's order: merge jobs, then the summary, then pipeline steps, then tickets in dispatch order (`next_ticket`, repeated while slots are free, skipping owned tickets). A job starts only when its keys are free and the limits of Decision 3 allow it. The scheduler then waits until a job ends, the poll interval passes or an interrupt arrives, and starts the next pass. Holds (`orch pause --all`, profile `hold`) and the `wip_limit` apply at each start as today.

Each job loads its own state copy (`load_state()`) and saves through `save_state`, whose per-entry merge already keeps changes of other copies; jobs own different tickets, so they change different entries. The scheduler's copy is reloaded at each pass.

With `max_parallel = 1` exactly one job runs at a time and the scheduler waits for it before offering the next, so the order of work is today's: the merge pass, the summary, the pipeline step, one ticket, the next pass.

Rejected:
- **Processes instead of threads.** Agents and gates are already child processes; the Python side mostly waits for them. Processes would need the state, the config and the plugins in each child and an IPC for ownership.
- **asyncio.** Every `bd`, `git` and agent call is a blocking `subprocess` call; rewriting them is out of proportion.
- **Only tickets in the pool, merges and pipeline in the scheduler.** A 13–18 min merge gate in the scheduler would stop every new start for its duration.

### 2. Ownership by keys, recorded in `runs` under the state lock

A job's keys are taken in memory by the scheduler (one thread decides, so no two jobs get one key) and recorded in a new state map `runs`, keyed by a job id `<pid>-<n>`:

```json
"runs": {"4711-3": {"kind": "ticket", "db": "app", "tid": "app-12", "pid": 4711,
                     "started": "2026-10-27T09:12:03", "merging": null}}
```

The entry is written when the job starts and removed when it ends, both through `save_state`. `orch status` reads it; startup recovery uses it (Decision 9). The single `running` marker is no longer written; an old one is still read by recovery and status. A ticket job's ticket key keeps the ticket from a second start even when a stale `bd ready` row still lists it. A merge job owns its target key for its whole queue; a ticket that is being merged is owned by that merge job, so no ticket job and no other merge picks it.

Branch moves get a second, short lock: `merge_into` and `sync_integration` hold an in-process lock per `(repo, branch)` while they read the old commit and move the ref. The compare-and-swap of `merge_into` stays the guard against moves by other processes; the lock only keeps orch's own threads from failing each other's swap needlessly, for example a ticket job that syncs its change's integration branch while that change's merge job moves it.

Rejected:
- **A claim in Beads (`bd update --claim`).** It needs state-in-beads (`beads-orch-1t6`) and costs a `bd` write per start; within one process an in-memory decision is exact.
- **Owning the integration branch for a whole ticket job.** A change's tickets would then run one at a time, which is what independent siblings should not do.

### 3. Count limits: `max_parallel`, `max_gates` and `[tools.<name>] max_parallel`

- **`max_parallel`** (profile key in `machine.toml`, integer ≥ 1, default 1): jobs running at once.
- **`max_gates`** (profile key, integer ≥ 1, default 1): gates running at once, every kind (attempt, rerun, merge, release, pipeline `command:` steps through the gate shell). A gate that would exceed it waits inside its job before it starts; the job keeps its slot. `orch doctor --gate` is outside the loop and not counted.
- **`[tools.<name>] max_parallel`** (`orch.toml`, integer ≥ 1, default: no limit): agent runs of that tool at once. A run that would exceed it waits before it starts. Rate limits and cost belong to the account a tool uses, which is shared by every machine of the workspace, so this key lives in `orch.toml`, not in a profile.

Profile changes apply to starts from the next pass on (ADR-0045 Decision 4): lowering `max_parallel` below the number of running jobs stops new starts until enough jobs ended; nothing running is stopped. Invalid values are rejected with the file and the key: a profile key by the settings-file check, the tool key by the config check (`orch run` exits 2, a reload keeps the old config).

Rejected:
- **`max_parallel` in `[general]` of `orch.toml`.** ADR-0045 moved per-machine limits to the machine file; `orch.toml` is shared by every host.
- **Gates counted against `max_parallel` only.** One parallel full gate fills this machine; two jobs whose gates overlap would overload it although `max_parallel = 2` is safe for agents.
- **A limit per model family or provider.** Rate-limit failures already pause a provider (ADR-0015); a family limit is a follow-up if the journal shows the need.

### 4. Resource use is journaled per agent run and gate

Agent lines and gate lines of `runs.jsonl` get two fields:
- `peak_rss_mb`: the largest sum of the resident set sizes of all processes in the run's process group, sampled every 2 s by one sampler thread of the pool from `/proc/<pid>/stat` (process group) and `/proc/<pid>/statm` (RSS); null where `/proc` is missing.
- `cpu_s`: user plus system CPU time of the group leader and its waited-for descendants, from `os.wait4` of the leader on POSIX (orch reaps the leader with `os.wait4` instead of `Popen.wait` and sets `returncode` itself); null on Windows and for a run killed before it was reaped.

Both are rounded numbers and contain no text. Reused gates have neither. Readers that do not know the fields ignore them, so older readers stay correct.

Rejected:
- **`resource.getrusage(RUSAGE_CHILDREN)`.** It sums every child of orch; with several jobs at once it cannot attribute CPU time to one run.
- **A dependency such as `psutil`.** ADR-0004/0035 forbid it; `/proc` and `os.wait4` are standard library.

### 5. Estimates from the last ten journal lines

The **need** of a start is estimated per `(work, repo, tool)`, where `work` is the agent's role kind (`implement`, `review`, `plan`, …) or the gate's stage (`attempt`, `merge`, `rerun`, `release`), and `tool` is the agent tool (empty for gates). orch reads the last ten journal lines of that key with non-null fields (at most once per pass, cached by the journal's size and mtime):
- memory: mean of `peak_rss_mb` × 1.25;
- CPU: mean of `cpu_s / duration_s` (cores used) × 1.25.

A key with no such line has no estimate. The margin and the window are constants in the module, not settings: the candidate asks for a rolling average with a margin, and there is no data yet to tune them.

Rejected:
- **The maximum instead of the mean.** One outlier, for example a run that hung, would block parallel starts of that work for its next ten runs.
- **Settings for the window and the margin.** Without measurements they are guesses; they can become keys when the follow-up's numbers show a need.

### 6. Admission control before each agent run and gate

Before an agent run or a gate starts inside a job, `pool.admit(need)` decides. If no other agent or gate of this orch runs, it admits at once: a single run is today's behaviour, and a run larger than the machine still runs alone. Otherwise it admits only when every check that the profile enables and the platform supports passes:

- **Memory** (`memory_reserve_mb` set; Linux): `MemAvailable` from `/proc/meminfo`, minus the headroom of running starts (for each, its memory estimate minus its current RSS sample, at least 0), minus the need's memory estimate, is at least `memory_reserve_mb`.
- **CPU** (`cpu_target` set, a percentage 10–100; POSIX): busy cores = the larger of the 1-minute load average (`os.getloadavg`) and the sum of the CPU estimates of running starts; busy cores plus the need's CPU estimate is at most `cpu_target` % of `os.cpu_count()`.
- **Swap** (`memory_reserve_mb` set; Linux): swap in use (`SwapTotal − SwapFree`) did not grow since the previous admission check by more than 64 MB.
- **Unknown need**: a start without an estimate is admitted only when nothing else runs.

A refused start waits inside its job; the job checks again when another start ends or after the poll interval. Waiting starts are served in the order they asked. Where a reading is unavailable (no `/proc`, no `getloadavg`), that check is skipped and `orch doctor` warns once per key (Decision 10).

Rejected:
- **Admission only at job start.** A ticket job's agent and its gate need very different resources; checking at each start fits the real need.
- **Holding back a ticket job until its gate would fit.** The gate comes after an agent run of minutes to hours; resources then differ.
- **Admitting by the load average alone.** It lags by a minute, so several starts in one pass would all see the machine idle; the sum of running estimates closes that gap.

### 7. Waiting is logged once and shown

A start that waits logs one line when it starts to wait and again only when its reason changes: `<ticket>: <agent run|attempt gate|merge gate|…> waits: <reason>`, with reasons `max_parallel 2 reached`, `max_gates 1 reached`, `tool claude-opus at max_parallel 1`, `memory: need 1400 MB, free 900 MB above reserve 512 MB`, `cpu: busy 10.5 of 12 cores, need 3.0, target 90 %`, `swap use growing`, `no estimate yet, waits until nothing else runs`. A ticket that cannot start because the job slots are full is not logged per pass; `orch status` shows it.

`orch status` gets a block after the schedule block:

```
Jobs (max_parallel 2, max_gates 1):
  4711-3 ticket app-12 (implementer, claude-opus) since 09:12, agent run
  4711-5 merge app/develop since 09:20, merge gate of app-9 (est. 1400 MB, 9.6 cores)
Waiting:
  app-14 attempt gate: max_gates 1 reached
```

Without `orch run` running, or without jobs, the block says `Jobs: none`. It reads `runs` from `state.json` and the waiting reasons from a small file the scheduler rewrites when they change (`<data>/pool.json`, local and not a state field); it starts nothing and writes nothing (ADR-0030).

Rejected:
- **Waiting reasons in `state.json`.** They change often and are only for display; writing them through `save_state` would cost a lock and a full write per change.

### 8. A snapshot slot per reader run

`refresh_snapshot` takes a slot: a run that needs reference snapshots leases the lowest free slot number `k` for its duration and gets `<snapshot_root>/<repo>` for `k = 0` and `<snapshot_root>/.slot-<k>/<repo>` for `k ≥ 1`. The slot is reset in place as today and kept for the next lease; at most `max_parallel` slots exist. The scheduler's spec reads (`specs.snapshot_dir`) use slot 0 and are skipped for a pass in which a job leases slot 0; they run at the next pass in which slot 0 is free. With `max_parallel = 1` only slot 0 exists, so paths and resets are today's.

Rejected:
- **One snapshot per commit, shared read-only.** The answerer writes its result file into the snapshot, so two runs at one commit would collide.
- **A fresh worktree per run, removed afterwards.** It costs a `git worktree add` per repo and run where a reset of a kept slot is enough.

### 9. Shutdown, recovery, restart and failures

- **First interrupt:** the scheduler starts no job and no waiting start; every running job finishes; orch exits when none runs. The log line names every running job's ticket or target.
- **Second interrupt:** orch stops every running agent and gate through the registry of running process groups (`_kill_tree` for each), sets each ticket of a ticket job back to `open` without counting an attempt, removes the jobs' `runs` entries, saves the state and exits 130. Merges and pipeline steps that are stopped leave their branches unmoved (the compare-and-swap happens after the gate) and run again at the next start.
- **Recovery at startup:** for every `runs` entry (and an old `running` marker) the lock holder finds, it reopens the entry's ticket unless it is closed or held, logs `recovered interrupted run: <ticket>`, and removes the entry. The other in-progress tickets are only reported, as today.
- **Restart after a release:** when the pipeline asks for a restart, the scheduler starts no new job; the restart happens when no job runs.
- **Unexpected error in a job:** the worker logs `<ticket>: job failed: <type>` with the traceback, keeps its `runs` entry so the next start recovers the ticket, and sets the stop flag; orch starts nothing more and exits 1 when the other jobs ended. `InstallChanged` and `CalledProcessError` are handled inside the job as today.

The temp sweep (ADR-0042) runs only at startup, before any job; the pid in each run dir name is orch's own pid for every job of the process, so the sweep never needs a list of live runs.

Rejected:
- **Killing the other jobs on an unexpected error.** They would lose their runs; today's crash also lost only the one ticket.

### 10. Settings checks, status and doctor

The settings-file check accepts the four profile keys with their ranges and rejects everything else as before (`max_parallel` and `max_gates` ≥ 1, `memory_reserve_mb` ≥ 0, `cpu_target` 10–100). `describe` shows them in the `now:` line. The doctor check `machine-settings` warns when a profile sets `memory_reserve_mb` and `/proc/meminfo` is missing, or `cpu_target` and `os.getloadavg` is missing, and still warns on `nice` under Windows.

### 11. One `bd` call at a time per database; one notification per question

`beads.bd` takes an in-process lock per database for each call orch makes, reads and writes alike, so orch starts at most one `bd` process per database at a time. `bd` processes started by agents (`orch-agent ask`, `orch-agent backlog`) and by the human's `orch` commands are separate processes, as they are next to `orch run` today; `bd` serializes them itself.

`kinds.notify_deferred` claims a question's deferred notification by re-reading the question file under the state lock, checking `notify_deferred` is still true, setting it false and saving, all under the lock; only the claimer sends. `cmd_ask` sets and clears the flag under the same lock.

Rejected:
- **No lock: let `bd` serialize.** It would multiply the `bd` processes of a pass by the number of jobs; `bd show` already takes seconds under load (candidate notes of 2026-10-25).
- **One lock for all databases.** Repos have separate databases, and a slow write in one should not hold the others.

### 12. Hooks, logging and the re-dispatch guard

- `hooks.emit` holds one lock, so plugins see one event at a time; it still catches and logs every exception.
- `util.log` holds a lock so lines of different threads never interleave.
- The re-dispatch guard of `beads-orch-myjr` moves to the ticket: after a ticket job ends, the scheduler records its progress mark; when the ticket is ready with the same mark at the next read, it is skipped until the scheduler is idle (no job runs and nothing can start), then the list is cleared, as today at the end of a pass.

## Invariants

- **No push, no tag:** unchanged; no job pushes.
- **Branch moves only through `merge_into`:** unchanged. The per-branch lock adds ordering inside the process; the compare-and-swap still rejects any target that moved, and every approval and the merge gate still come before the move. The release step still moves only the release branch and the base branch it may move.
- **Hooks never stop the loop:** unchanged; `emit` still catches every exception and now also serializes events.
- **Agent output is untrusted:** unchanged. Journal resource fields are numbers orch measures itself; no agent output reaches admission.
- **Concurrent commands do not lose state changes:** unchanged; jobs are one more kind of writer through the same per-entry merge.

## Risks / Trade-offs

- **A job reads a reloaded config mid-run.** `Config.reload_if_changed` replaces attributes one by one; a job that reads `C.roles` during a reload may see the new value for its next step. Reloads are rare and were impossible during a run before. Accepted; documented in `docs/architecture.md`.
- **Two parallel gates slow each other.** Admission bounds memory and CPU, not I/O. `max_gates` defaults to 1, so gates stay serial unless the profile raises it.
- **A start larger than the machine still runs alone.** That is today's behaviour and avoids a start that never runs; the reserve then only applies while something else runs.
- **Estimates lag behind changes in the test suite.** A suite that doubled its memory is underestimated for up to ten runs; the swap check and the reserve catch the worst of it.
- **Concurrency bugs.** Races between jobs are harder to test than a serial loop. The default `max_parallel = 1` keeps today's order, the integration tests run two fake-agent tickets at once, and the Workflow follow-up raises the limit on this machine only after one week at 2.
- **An agent edits `machine.toml` or `orch.toml` to raise limits.** That gains no code execution or privilege; the operator sees the limits in `orch status`. Like ADR-0045's settings-file risk: rated likelihood 2, impact 2, inside the acceptance band of ADR-0044.

## Migration

Nothing to migrate. Without a settings file, or with `max_parallel = 1`, orch runs one job at a time in today's order, uses today's snapshot paths and journals two more fields. A `state.json` with a `running` marker from an older orch is recovered at the first start. An older orch started on a state with `runs` ignores the map; tickets left `in_progress` by a newer orch are then listed as possibly orphaned, as any such ticket is today.
