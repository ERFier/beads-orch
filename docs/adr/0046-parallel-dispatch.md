# ADR-0046: Parallel dispatch: jobs in a worker pool with limits per machine, gate and tool

Status: Accepted · Date: 2026-10-26 · Candidate `beads-orch-dxl` · Spec `openspec/changes/parallel-dispatch` · Amended by ADR-0049 (Decision 6: gate estimates prefer like gates), ADR-0052 (a job claims target keys from inside, wanted keys refused by `Pool.start`; the base sync at dispatch skips a busy integration branch), [ADR-0110](0110-dispatch-hold.md) (Decisions 5 and 6: an unknown need falls back to wider history) · Builds on ADR-0045 (machine-local profiles; Decision 3 left `max_parallel`, a memory reserve and a CPU target to `beads-orch-dxl`), ADR-0042 (per-run temp dirs, startup sweep), ADR-0030 (short commands read-only, holds), ADR-0026 (pipeline steps, the release restart), ADR-0019 (integration branches, `merge_into` compare-and-swap), ADR-0015 (provider pauses), ADR-0004 and ADR-0035 (standard library only: no `psutil`), ADR-0044 (risk rating and acceptance band)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0049](0049-gate-profile-journal.md) (D5): gate estimates prefer lines of the active gate profile; [ADR-0052](0052-merge-queue.md) (D2): jobs claim target keys from inside; wanted keys refused by Pool.start; [ADR-0072](0072-gate-cpu-share.md) (D6): gate CPU check uses gate_cpu_target; only 0072's status says so, 0046 does not list it; [ADR-0081](0081-state-in-beads.md) (D2): adopts the rejected Beads claim (bd update --claim) for every ticket orch runs; [ADR-0098](0098-pool-admission.md) (D3, D6, D7): a waiting start parks its job and gives its slot back; parked starts go first; [ADR-0110](0110-dispatch-hold.md) (D5, D6): unknown need falls back to wider history before 'waits until nothing else runs'; [ADR-0138](0138-admission-manager.md) (D3, D6): resource and count checks move into AdmissionManager, unchanged; [ADR-0146](0146-release-gate-first.md) (D7): a waiting release gate goes first and holds other gates; FIFO otherwise.

Amended by ADR-0098 (Decisions 5–7, 2026-11-02): with `max_parallel` ≥ 2 a start that waits in admission parks its job and gives its slot back, at most `max_parallel` jobs are parked, and an admitted parked start takes the next free slot before new jobs (`waiting for a job slot`).

## Context

- **orch runs strictly one thing at a time.** `loop.run` processes one ticket to the end before it picks the next, and the merge pass, the approval summary and pipeline steps run inside the same loop between tickets (candidate `beads-orch-dxl`, discussed 2026-10-07). Worktrees already isolate the files of each ticket; what blocks parallel runs is the one blocking loop, one shared snapshot worktree per repo that is reset before every planner, architect, reviewer and answerer run, a single `running` marker in `state.json`, and no ordering of merges per target branch.
- **A change keeps orch busy for only part of its span.** The run journal of the last six changes (measured 2026-10-24, comment on `beads-orch-dxl`), span / busy: 3.5 h / 2.1 h (agent-prompt-rules), 9.4 h / 2.1 h (docs-only-gate), 6.2 h / 5.5 h (shared-gate-failure), 3.8 h / 3.1 h (test-budget-measurement), 9.5 h / 2.5 h (secrets), 13.8 h / 1.2 h (review-quality). Most idle time was human questions, which question-triage (`beads-orch-q28q`) has since routed to the opus answerer. In the busy part, gates take about as long as agents: the full merge gate takes 13–18 min with `-n auto` on 12 cores.
- **Two heavy runs at once overload this machine.** The devcontainer has 4 GB RAM and 12 cores. One parallel merge gate uses all cores and about 1–2 GB. On 2026-10-19/20 orch's merge gate and a release gate together drove the load to 19 with 237 MB free and swap in use, and on 2026-10-20 a test pass was killed for low memory. The container broke on 2026-10-23 under a gate plus repeated `bd` calls. A concurrent full gate with `-n 4` still slowed orch's merge gate (`kwda`, 1081 s). Parallel dispatch is therefore only safe with limits per machine, a separate limit for gates, and admission by measured resource use (user input of 2026-10-20).
- **The limits depend on the machine and the time of day.** Office hours (ADR-0045, merged 2026-10-26) introduced machine-local profiles and left `max_parallel`, a memory reserve and a CPU target to this change; they are rejected as unknown profile keys today.
- **User decision of 2026-10-26.** One worker pool inside one `orch run` per workspace, with ownership in orch's own state under the existing state lock. Several orch processes on one workspace and ticket claims in Beads stay with state-in-beads (`beads-orch-1t6`) and orch-remote (`beads-orch-4bz`).
- **Races that a serial loop hid become real.** With the loop blocked during an agent run, an agent's `orch-agent ask` never raced a loop pass; with workers it does, and the accepted double notification of a deferred question (`beads-orch-qs2e`) becomes a real race. The same-ticket re-dispatch guard (`beads-orch-myjr`) is defined per pass, and a pool has no single pass. Each `bd` write took 27–30 s before the JSONL export was turned off on 2026-10-25 and takes about 4 s now; `bd show` takes seconds under load.
- **Not measured:** how much shorter a change's span gets with two or more jobs at once, and how much a gate slows down next to an agent run. No requirement depends on these numbers: with the default `max_parallel = 1` orch keeps its serial behaviour, and parallel runs start only where a profile allows them and admission finds room. The Workflow follow-up compares span and busy time per change from the journal before and after raising `max_parallel`.

Code facts the decisions rely on:

- **The loop pass.** `loop.run` reloads `orch.toml` and the machine settings (`schedule.update`), loads the state, expires pauses, computes the dispatch hold, syncs work packages and specs, prunes expedite marks, runs the merge pass `_merge_pending_ready` (unless a profile holds `merges`), the gate-debt check, the approval summary `_summarize_waiting`, rank triggers, `pipeline.tick` (unless held), `read_ready`, `notify_human_tasks`, and finally `next_ticket` and the ticket's processor. Every step runs in the one thread; an agent run or a 13–18 min merge gate blocks everything else.
- **State.** `save_state` already merges per entry: under `state.lock` (an `O_EXCL` file) it re-reads `state.json`, applies only the entries this copy changed since its load (`_State._base`), and writes atomically. Two copies that change different entries do not lose each other's changes (requirement "Concurrent commands do not lose state changes"). The single `running` marker (`db`, `tid`, `pid`, `started`, optionally the merged ticket) drives startup recovery and `orch status`.
- **Snapshots.** `gitops.refresh_snapshot(dbs)` keeps one detached worktree per repo at `<snapshot_root>/<repo>` and resets it (`checkout -f`, `clean -fd`) before planner, architect, reviewer, answerer and system-role runs (`reference_dirs`); the answerer runs with the snapshot as its working directory and its result path. `specs.snapshot_dir` reads change folders from the same path in the loop pass.
- **Branch moves.** Only `merge_into` (from `do_merge`, the change merge, and the pipeline's release step) and `sync_integration` (at worktree creation of a change member and before merges) move branches. `merge_into` is a compare-and-swap; a moved target makes `do_merge` re-run its base check once and then wait (`moved`).
- **Processes.** Agents and gates run through `util.sh(..., group=True)` in their own session; `_kill_tree` stops the group. Each run gets its own temp dir `<temp_root>/<label>-<pid>-<hex>/tmp` (ADR-0042); the startup sweep keeps dirs of a live pid. The current profile comes from `schedule.current()`; gates get `ORCH_GATE_WORKERS` and `nice` from it (ADR-0045).

### Requirement numbers

ADR-0044 Decision 5: functional rules go to OpenSpec specs. The twelve added requirements get ids in spec order and class `spec` in the threat model's Requirement index (no REQ rows); tests are named `test_req263_…` … `test_req274_…`. REQ-263..REQ-274 were the next free ids after REQ-262 on `develop` (8cd8518, 2026-10-26).

| ID | Requirement | Capability |
|---|---|---|
| REQ-263 | Work runs as jobs in a worker pool | `parallel-dispatch` |
| REQ-264 | A job owns its ticket, target branch or pipeline | `parallel-dispatch` |
| REQ-265 | Gates and tools have their own limits | `parallel-dispatch` |
| REQ-266 | Resource needs are estimated from the journal | `parallel-dispatch` |
| REQ-267 | Admission control keeps the machine inside its limits | `parallel-dispatch` |
| REQ-268 | A waiting start is logged once per reason | `parallel-dispatch` |
| REQ-269 | Each reader run has its own snapshot slot | `parallel-dispatch` |
| REQ-270 | orch's bd calls run one at a time per database | `parallel-dispatch` |
| REQ-271 | A ticket whose run changed nothing waits until idle | `parallel-dispatch` |
| REQ-272 | Restarts and job failures wait for running jobs | `parallel-dispatch` |
| REQ-273 | Agent and gate lines record resource use | `run-journal` |
| REQ-274 | Running jobs and waiting starts are shown | `status-report` |

The modified requirements keep their ids and index lines: "Graceful shutdown" (REQ-9) and "Recovery of an interrupted ticket" (no REQ id) of `dispatcher-lifecycle`, "The settings file is checked" (REQ-256) and "Status and doctor show the schedule" (REQ-262) of `office-hours`. Their existing tests stay and are extended.

## Decision

### 1. A scheduler thread and a pool of worker threads (REQ-263)

`loop.run` keeps its pass but no longer runs long work itself. The pass becomes the **scheduler**: the reloads, the state load, pause expiry, holds, syncs, expedite pruning, gate debt, rank triggers, `read_ready` and `notify_human_tasks` stay in the scheduler thread; they are short and make only `bd` and `git` calls. Long work becomes **jobs**, each run in a worker thread from a pool of at most `max_parallel` threads:

| Job kind | What it does | Keys it owns |
|---|---|---|
| `merge` | the merges into one target branch of one repo, in today's order of the merge pass | `target:<repo>:<branch>` and each merged ticket (`ticket:<repo>:<id>`) while it merges |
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

### 2. Ownership by keys, recorded in `runs` under the state lock (REQ-264)

A job's keys are taken in memory by the scheduler (one thread decides, so no two jobs get one key) and recorded in a new state map `runs`, keyed by a job id `<pid>-<n>` (orch's pid and a counter of the process):

```json
"runs": {"4711-3": {"kind": "ticket", "db": "app", "tid": "app-12", "pid": 4711,
                     "started": "2026-10-27T09:12:03", "merging": null}}
```

The entry is written when the job starts and removed when it ends, both through `save_state`. `orch status` reads it; startup recovery uses it (Decision 9). The single `running` marker is **read but no longer written**: recovery and status still read an old one. A ticket job's ticket key keeps the ticket from a second start even when a stale `bd ready` row still lists it. A merge job owns its target key for its whole queue; a ticket that is being merged is owned by that merge job (its `merging` field names it), so no ticket job and no other merge picks it.

Branch moves get a second, short lock: `merge_into` and `sync_integration` hold an in-process lock per `(repo, branch)` while they read the old commit and move the ref. The compare-and-swap of `merge_into` stays the guard against moves by other processes; the lock only keeps orch's own threads from failing each other's swap needlessly, for example a ticket job that syncs its change's integration branch while that change's merge job moves it.

Rejected:
- **A claim in Beads (`bd update --claim`).** It needs state-in-beads (`beads-orch-1t6`) and costs a `bd` write per start; within one process an in-memory decision is exact.
- **Owning the integration branch for a whole ticket job.** A change's tickets would then run one at a time, which is what independent siblings should not do.

### 3. Count limits: `max_parallel`, `max_gates` and `[tools.<name>] max_parallel` (REQ-265, REQ-256)

- **`max_parallel`** (profile key in `machine.toml`, integer ≥ 1, default 1): jobs running at once.
- **`max_gates`** (profile key, integer ≥ 1, default 1): gates running at once, every kind (attempt, rerun, merge, release, pipeline `command:` steps through the gate shell). A gate that would exceed it waits inside its job before it starts; the job keeps its slot. `orch doctor --gate` is outside the loop and not counted.
- **`[tools.<name>] max_parallel`** (`orch.toml`, integer ≥ 1, default: no limit): agent runs of that tool at once. A run that would exceed it waits before it starts. Rate limits and cost belong to the account a tool uses, which is shared by every machine of the workspace, so this key lives in `orch.toml`, not in a profile.

Profile changes apply to starts from the next pass on (ADR-0045 Decision 4): lowering `max_parallel` below the number of running jobs stops new starts until enough jobs ended; nothing running is stopped. Invalid values are rejected with the file and the key: a profile key by the settings-file check (REQ-256), the tool key by the config check (`orch run` exits 2, a reload keeps the old config and logs the error).

Rejected:
- **`max_parallel` in `[general]` of `orch.toml`.** ADR-0045 moved per-machine limits to the machine file; `orch.toml` is shared by every host.
- **Gates counted against `max_parallel` only.** One parallel full gate fills this machine; two jobs whose gates overlap would overload it although `max_parallel = 2` is safe for agents.
- **A limit per model family or provider.** Rate-limit failures already pause a provider (ADR-0015, "Provider pauses" in docs/architecture.md); a family limit is a follow-up if the journal shows rate-limit failures under parallel runs.

### 4. Resource use is journaled per agent run and gate (REQ-273)

Agent lines and gate lines of `runs.jsonl` get two fields:
- `peak_rss_mb`: the largest sum of the resident set sizes of all processes in the run's process group, sampled every **2 s** by one sampler thread of the pool from `/proc/<pid>/stat` (process group) and `/proc/<pid>/statm` (RSS); null where `/proc` is missing.
- `cpu_s`: user plus system CPU time of the group leader and its waited-for descendants, from `os.wait4` of the leader on POSIX (orch reaps the leader with `os.wait4` instead of `Popen.wait` and sets `returncode` itself); null on Windows and for a run killed before it was reaped.

Both are rounded numbers and contain no text. Reused gates have neither field (absent, not null). Readers that do not know the fields ignore them, and a line without them counts as null, so older readers and older lines stay correct.

Rejected:
- **`resource.getrusage(RUSAGE_CHILDREN)`.** It sums every child of orch; with several jobs at once it cannot attribute CPU time to one run.
- **A dependency such as `psutil`.** ADR-0004/ADR-0035 forbid it; `/proc` and `os.wait4` are standard library.

### 5. Estimates from the last ten journal lines (REQ-266)

The **need** of a start is estimated per `(work, repo, tool)`, where `work` is the agent's role kind (`implement`, `review`, `plan`, …) or the gate's stage (`attempt`, `merge`, `rerun`, `release`), and `tool` is the agent tool (empty for gates). orch reads the **last ten** journal lines of that key with non-null fields (at most once per pass, cached by the journal's size and mtime):
- memory: mean of `peak_rss_mb` × **1.25**;
- CPU: mean of `cpu_s / duration_s` (cores used) × **1.25**.

A key with no such line has no estimate. The margin and the window are constants in `pool.py`, not settings: the candidate asks for a rolling average with a margin, and there is no data yet to tune them.

Rejected:
- **The maximum instead of the mean.** One outlier, for example a run that hung, would block parallel starts of that work for its next ten runs.
- **Settings for the window and the margin.** Without measurements they are guesses; they can become keys when the follow-up's numbers show a need.

Amended by [ADR-0110](0110-dispatch-hold.md) (2026-11-03): a key with no such line is no longer without an estimate at once. `pool.estimate` walks a fallback chain and takes the first set with measured lines: the start's own key, then the same work in the repo with any tool (agent runs only), then the same type (agent or gate) in the repo; the window, mean and margin stay the same, and the waiting reason names a fallback source.

### 6. Admission control before each agent run and gate (REQ-267)

Before an agent run or a gate starts inside a job, `pool.admit(need)` decides. If no other agent or gate of this orch runs, it admits at once: a single run is today's behaviour, and a run larger than the machine still runs alone. Otherwise it admits only when every check that the profile enables and the platform supports passes:

- **Memory** (`memory_reserve_mb` set, integer ≥ 0; Linux): `MemAvailable` from `/proc/meminfo`, minus the headroom of running starts (for each, its memory estimate minus its current RSS sample, at least 0), minus the need's memory estimate, is at least `memory_reserve_mb`.
- **CPU** (`cpu_target` set, a percentage 10–100; POSIX): busy cores = the larger of the 1-minute load average (`os.getloadavg`) and the sum of the CPU estimates of running starts; busy cores plus the need's CPU estimate is at most `cpu_target` % of `os.cpu_count()`.
- **Swap** (`memory_reserve_mb` set; Linux): swap in use (`SwapTotal − SwapFree`) did not grow by more than **64 MB** since the previous admission check.
- **Unknown need**: a start without an estimate is admitted only when nothing else runs.

Without `memory_reserve_mb` and `cpu_target` admission is off and only the count limits apply. A refused start waits inside its job; the job checks again when another start ends or after the poll interval. Waiting starts are served in the order they asked. Where a reading is unavailable (no `/proc`, no `getloadavg`), that check is skipped and `orch doctor` warns once per key (Decision 10).

Rejected:
- **Admission only at job start.** A ticket job's agent and its gate need very different resources; checking at each start fits the real need.
- **Holding back a ticket job until its gate would fit.** The gate comes after an agent run of minutes to hours; resources then differ.
- **Admitting by the load average alone.** It lags by a minute, so several starts in one pass would all see the machine idle; the sum of running estimates closes that gap.

Amended by [ADR-0110](0110-dispatch-hold.md) (2026-11-03): with the fallback chain of Decision 5, only a repo without any measured line of the start's type (agent run or gate) keeps the "unknown need" rule, "waits until nothing else runs"; every other start is checked against its own or its fallback estimate.

*Amendment 2026-11-06:* amended by [ADR-0138](0138-admission-manager.md) Decision 5: the resource checks of this decision and the count checks of `max_gates` and the tool `max_parallel` (Decision 3) move from `pool.Admission._reason` into `AdmissionManager.resource`, unchanged in order and text; `pool.Admission` keeps the wait, the parking and the queue file, and `pool.Pool` keeps the job slots (`max_parallel`) and the key ownership.

### 7. Waiting is logged once and shown (REQ-268, REQ-274)

A start that waits logs one line when it starts to wait and again only when its reason changes: `<ticket>: <agent run|attempt gate|merge gate|…> waits: <reason>`, with reasons `max_parallel 2 reached`, `max_gates 1 reached`, `tool claude-opus at max_parallel 1`, `memory: need 1400 MB, free 900 MB above reserve 512 MB`, `cpu: busy 10.5 of 12 cores, need 3.0, target 90 %`, `swap use growing`, `no estimate yet, waits until nothing else runs`. A ticket that cannot start because the job slots are full is not logged per pass; `orch status` shows it.

`orch status` gets a block after the schedule block:

```
Jobs (max_parallel 2, max_gates 1):
  4711-3 ticket app-12 (implementer, claude-opus) since 09:12, agent run
  4711-5 merge app/develop since 09:20, merge gate of app-9 (est. 1400 MB, 9.6 cores)
Waiting:
  app-14 attempt gate: max_gates 1 reached
```

Without `orch run` running, or without jobs, the block says `Jobs: none`. It reads `runs` from `state.json` and the waiting reasons from a small file the scheduler rewrites (atomically) when they change, **`<data>/pool.json`**: local to the data directory, not a state field and not written through `save_state`. `orch status` starts nothing and writes nothing (ADR-0030).

Rejected:
- **Waiting reasons in `state.json`.** They change often and are only for display; writing them through `save_state` would cost a lock and a full write per change.

*Amendment 2026-11-07:* Amended by [ADR-0146](0146-release-gate-first.md) (release gate first): waiting starts are served first in, first out, except that a waiting release gate goes first (REQ-673) and holds other gates while it waits for `max_gates` or the gate CPU share (REQ-674); the reason list gains `waiting for release gate`, and `<data>/pool.json` lists the waiting starts in the new order (REQ-268 modified).

### 8. A snapshot slot per reader run (REQ-269)

`refresh_snapshot` takes a slot: a run that needs reference snapshots leases the lowest free slot number `k` for its duration and gets `<snapshot_root>/<repo>` for `k = 0` and `<snapshot_root>/.slot-<k>/<repo>` for `k ≥ 1`. The slot is reset in place as today and kept for the next lease; at most `max_parallel` slots exist, and no slot is reset while leased. The scheduler's spec reads (`specs.snapshot_dir`) use slot 0 and are skipped for a pass in which a job leases slot 0; they run at the next pass in which slot 0 is free. With `max_parallel = 1` only slot 0 exists, so paths and resets are today's.

Rejected:
- **One snapshot per commit, shared read-only.** The answerer writes its result file into the snapshot, so two runs at one commit would collide.
- **A fresh worktree per run, removed afterwards.** It costs a `git worktree add` per repo and run where a reset of a kept slot is enough.

### 9. Shutdown, recovery, restart and failures (REQ-272, REQ-9, Recovery of an interrupted ticket)

- **First interrupt:** the scheduler starts no job and no waiting start; every running job finishes; orch exits when none runs. The log line names every running job's ticket or target.
- **Second interrupt:** orch stops every running agent and gate through the registry of running process groups (`_kill_tree` for each), sets each ticket of a ticket job back to `open` without counting an attempt, removes the jobs' `runs` entries, saves the state and exits 130. Merges and pipeline steps that are stopped leave their branches unmoved (the compare-and-swap happens after the gate) and run again at the next start.
- **Recovery at startup:** for every `runs` entry (and an old `running` marker) the lock holder finds, it reopens the entry's ticket unless it is closed or held, logs `recovered interrupted run: <ticket>`, and removes the entry. The other in-progress tickets are only reported, as today.
- **Restart after a release:** when the pipeline asks for a restart, the scheduler starts no new job; the restart happens when no job runs.
- **Unexpected error in a job:** the worker logs `<ticket>: job failed: <type>` with the traceback, keeps its `runs` entry so the next start recovers the ticket, and sets the stop flag; orch starts nothing more and exits 1 when the other jobs ended. `InstallChanged` and `CalledProcessError` are handled inside the job as today.

The temp sweep (ADR-0042) runs only at startup, before any job; the pid in each run dir name is orch's own pid for every job of the process, so the sweep never needs a list of live runs.

Rejected:
- **Killing the other jobs on an unexpected error.** They would lose their runs; today's crash also lost only the one ticket.

### 10. Settings checks, status and doctor (REQ-256, REQ-262)

The settings-file check accepts the four profile keys with their ranges and rejects everything else as before (`max_parallel` and `max_gates` integers ≥ 1, `memory_reserve_mb` integer ≥ 0, `cpu_target` integer 10–100; `bool` is not an integer, as for `gate_workers`). `describe` shows them in the `now:` line. The doctor check `machine-settings` warns when a profile sets `memory_reserve_mb` and `/proc/meminfo` is missing, or `cpu_target` and `os.getloadavg` is missing, and still warns on `nice` under Windows.

### 11. One `bd` call at a time per database; one notification per question (REQ-270)

`beads.bd` takes an in-process lock per database for each call orch makes, reads and writes alike, so `orch run` starts at most one `bd` process per database at a time from all its jobs and the scheduler. `bd` processes started by agents (`orch-agent ask`, `orch-agent backlog`) and by the human's `orch` commands are separate processes, as they are next to `orch run` today; `bd` serializes them itself.

`kinds.notify_deferred` claims a question's deferred notification by re-reading the question file under the state lock, checking `notify_deferred` is still true, setting it false and saving, all under the lock; only the claimer sends. `cmd_ask` sets and clears the flag under the same lock. This closes the race of `beads-orch-qs2e`.

Rejected:
- **No lock: let `bd` serialize.** It would multiply the `bd` processes of a pass by the number of jobs; `bd show` already takes seconds under load (candidate notes of 2026-10-25).
- **One lock for all databases.** Repos have separate databases, and a slow write in one should not hold the others.

### 12. Hooks, logging and the re-dispatch guard (REQ-271)

- `hooks.emit` holds one lock, so plugins see one event at a time; it still catches and logs every exception.
- `util.log` holds a lock so lines of different threads never interleave.
- The re-dispatch guard of `beads-orch-myjr` moves to the ticket: after a ticket job ends, the scheduler records its progress mark (status, labels, state entry); when the ticket is ready with the same mark at the next read, orch logs `<id>: run changed nothing, skipped until idle` once and skips it until the scheduler is idle (no job runs and nothing can start); then the list is cleared, as today at the end of a pass.

### Non-goals

- Several orch processes on one workspace, and ticket claims in Beads: state-in-beads (`beads-orch-1t6`) and orch-remote (`beads-orch-4bz`).
- Limits per model family or provider (see Decision 3).
- Allocation of ADR, REQ, R- and STRIDE numbers that sees every open branch (parallel changes already exist through integration branches, first live conflict 2026-10-25, ADR-0038); a Workflow follow-up files a candidate.
- Interrupting, throttling or re-nicing a running job when resources get tight; admission by memory on Windows or macOS (no `MemAvailable` without `/proc`): there only the count limits apply.
- Duration estimates for tickets and changes (`beads-orch-esx`), which can read the new journal fields later.
- Changing this repo's `machine.toml` or `orch.toml`: a Workflow follow-up after the release.

## Invariants

- **No push, no tag:** unchanged; no job pushes.
- **Branch moves only through `merge_into`:** unchanged. The per-`(repo, branch)` lock adds ordering inside the process; the compare-and-swap still rejects any target that moved, and every approval and the merge gate still come before the move. The release step still moves only the release branch and the base branch it may move (ADR-0026).
- **Hooks never stop the loop:** unchanged; `emit` still catches every exception and now also serializes events.
- **Agent output is untrusted:** unchanged. Journal resource fields are numbers orch measures itself; no agent output reaches admission, and the `TEST:` line stays the only command taken from a ticket. No `shell=True`; the new readings are file reads of `/proc` and `os.wait4`, `os.getloadavg`, `os.cpu_count`, no new subprocess.
- **Concurrent commands do not lose state changes:** unchanged; jobs are one more kind of writer through the same per-entry merge.
- **Serial default:** with no settings file or `max_parallel = 1`, orch does the same work in the same order as before, with today's snapshot paths. Tests stay offline.

## Consequences and risks

| Risk | Rating (ADR-0044) | Treatment |
|---|---|---|
| **An agent edits `machine.toml` or `orch.toml` to raise limits.** An agent running as the operator's user could, outside its confinement, raise `max_parallel`, `max_gates` or a tool limit, or drop the reserve. That gains no code execution or privilege; at worst the machine is overloaded as before ADR-0045, and the operator sees the limits in `orch status`. Like ADR-0045's settings-file risk. | L2 / I2 | Accepted (band) |
| **A job reads a reloaded config mid-run.** `Config.reload_if_changed` replaces attributes one by one; a job that reads `C.roles` during a reload may see the new value for its next step. Reloads are rare and were impossible during a run before. | — | Accepted; documented in `docs/architecture.md` |
| **Two parallel gates slow each other.** Admission bounds memory and CPU, not I/O. | — | `max_gates` defaults to 1, so gates stay serial unless the profile raises it. |
| **A start larger than the machine still runs alone.** That is today's behaviour and avoids a start that never runs; the reserve then only applies while something else runs. | — | Accepted (intended). |
| **Estimates lag behind changes in the test suite.** A suite that doubled its memory is underestimated for up to ten runs. | — | The swap check and the reserve catch the worst of it. |
| **Concurrency bugs.** Races between jobs are harder to test than a serial loop. | — | The default `max_parallel = 1` keeps today's order; integration tests run two fake-agent tickets at once with event-order markers; the Workflow follow-up raises the limit on this machine only after one week at 2. |

Other consequences:

- Contract surface: new `orch.toml` key `[tools.<name>] max_parallel` (integer ≥ 1, default no limit); new `machine.toml` profile keys `max_parallel`, `max_gates` (integers ≥ 1, default 1), `memory_reserve_mb` (integer ≥ 0) and `cpu_target` (integer 10–100), the last two off when absent; new state field `runs` (the `running` marker is read, no longer written); new journal fields `peak_rss_mb` and `cpu_s` on agent and gate lines (null where unavailable, absent on reused gates); new local file `<data>/pool.json`. **No** new result-file field, hook event, kind, label, prompt placeholder, CLI command, dependency or environment variable. Not BREAKING for `orch.toml` or result files.
- New module `src/beads_orch/pool.py`; `orch-agent` (`agentcli`) never imports it.
- `tests/fakes/` (fake `bd`, fake agent) is unchanged; the bundled prompts are unchanged.
- One `added` changelog fragment for the change.

## Implementation guidance

### `src/beads_orch/pool.py` (new; standard library only; imports `util`, `journal`, `schedule` at most)

```python
ESTIMATE_WINDOW = 10        # journal lines per (work, repo, tool)
ESTIMATE_MARGIN = 1.25
SAMPLE_INTERVAL_S = 2.0
SWAP_GROWTH_MB = 64

JobKind = Literal["merge", "summary", "pipeline", "ticket"]

def ticket_key(db: str, tid: str) -> str: ...          # "ticket:<repo>:<id>"
def target_key(db: str, branch: str) -> str: ...       # "target:<repo>:<branch>"
def pipeline_key(db: str) -> str: ...                  # "pipeline:<repo>"
SUMMARY_KEY = "summary"

@dataclass(frozen=True)
class Need:
    work: str                   # role kind or gate stage
    repo: str
    tool: str                   # "" for gates
    gate: bool
    mem_mb: float | None        # None = no estimate
    cores: float | None

@dataclass(frozen=True)
class Readings:                 # injected in unit tests
    mem_available_mb: float | None
    swap_used_mb: float | None
    load1: float | None
    cpus: int

@dataclass
class Job:
    id: str                     # "<pid>-<n>"
    kind: JobKind
    keys: frozenset[str]
    db: str | None
    tid: str | None
    started: str                # journal.iso
    merging: str | None = None

class Pool:
    def __init__(self, max_parallel: Callable[[], int], max_gates: Callable[[], int]) -> None: ...
    def owned(self, key: str) -> bool: ...
    def free_slots(self) -> int: ...
    def start(self, kind: JobKind, keys: Iterable[str], fn: Callable[[], None], *, db: str | None, tid: str | None) -> Job | None:
        # None when a key is owned or no slot is free; writes runs[job.id] via save_state
    def wait(self, timeout: float) -> None: ...        # returns when a job ends, timeout, or stop()
    def running(self) -> list[Job]: ...
    def stop(self) -> None: ...                         # first interrupt / restart / failure: no new starts
    failed: bool                                        # set by a worker on an unexpected error

def estimate(lines: list[dict], work: str, repo: str, tool: str) -> tuple[float | None, float | None]: ...  # pure
def read_readings(proc_root: Path = Path("/proc")) -> Readings: ...   # None fields where unavailable
def admit(need: Need, label: str) -> AbstractContextManager[None]:
    # blocks inside the job until count limits (max_gates, tool max_parallel) and Decision 6 pass;
    # logs "<label> waits: <reason>" on each change of reason; FIFO order; registers the start
def lease_snapshot_slot(max_slots: int) -> AbstractContextManager[int]: ...
def write_waiting(path: Path) -> None: ...             # <data>/pool.json, atomic replace
def read_waiting(path: Path) -> list[dict]: ...        # for orch status; [] on a missing or bad file
```

Error paths: unreadable `/proc` files → the reading is `None` and that check is skipped; a bad or missing `pool.json` → `orch status` shows no waiting starts; an exception in `fn` → logged `<ticket>: job failed: <type>` with the traceback, `runs` entry kept, `failed` and `stop()` set.

### Callers

- `loop.py`: the pass becomes the scheduler (Decision 1); offers merge jobs per target, the summary, pipeline jobs per repo and ticket jobs in dispatch order; startup recovery over `runs` plus an old `running` marker; first/second interrupt, release restart and failure exit 1 (Decision 9); the per-ticket stall guard (Decision 12).
- `state.py`: helpers `add_run(s, job)`, `remove_run(s, job_id)` and `runs(s)` under the existing per-entry merge; `running` read only.
- `schedule.py`: `Profile` gains `max_parallel: int = 1`, `max_gates: int = 1`, `memory_reserve_mb: int | None = None`, `cpu_target: int | None = None`; checks and `describe` per Decision 10.
- `config.py`: `[tools.<name>] max_parallel` (int ≥ 1, `bool` rejected), error names `tools.<name>.max_parallel`.
- `util.py`: a registry of running process groups (for the second interrupt), `os.wait4` reaping with `cpu_s`, the RSS sampler thread, a lock around `log`.
- `beads.py`: a `threading.Lock` per database around the subprocess in `bd`.
- `gitops.py`: `refresh_snapshot`/`reference_dirs` take a leased slot; `_gate_once` enters `pool.admit` (not `probe_gate`); the per-`(repo, branch)` lock in `merge_into` and `sync_integration`.
- `agents.py`: `run_agent` enters `pool.admit` with the tool limit.
- `journal.py`: `append_agent` and `append_gate` take `peak_rss_mb` and `cpu_s`; reused gates write neither.
- `kinds.py`: `notify_deferred` claims under the state lock; `cli.cmd_ask` sets and clears under it.
- `hooks.py`: one lock in `emit`.
- `cli.py` `cmd_status`: the Jobs block (Decision 7); `doctor.py` `machine-settings`: the new limits and warnings.
- `agentcli.py`: unchanged; it must not import `pool`.

### Tests (offline; `tests/fakes/` unchanged; no wall-clock assertions)

Unit tests inject readings (`/proc` text, load average, journal lines) and fake clocks: `test_req265_…`, `test_req266_…`, `test_req267_…`, `test_req268_…`, `test_req256_…` (new keys), `test_req273_…` (field writing and reading). Integration tests with the fake agent and fake `bd` in temporary repos show concurrency by event order (a marker file the fake agent waits for): `test_req263_…`, `test_req264_…`, `test_req269_…`, `test_req270_…`, `test_req271_…`, `test_req272_…`, `test_req274_…`, the extended REQ-9 and recovery tests. One e2e test in `tests/e2e/test_flow.py` runs two tickets of independent changes at once end to end.

### Docs

`docs/architecture.md` (module row for `pool.py`, the loop as scheduler and pool, the per-ticket stall guard, the security model's note on concurrency and the mid-run config reload), `docs/extending.md` ("Office hours" profile keys, `[tools.<name>] max_parallel`, the journal fields), the template `orch.toml` (commented `[tools.<name>] max_parallel`), `docs/security/threat-model.md` (assessment of the new keys and concurrency, the accepted risk row), `README.md` (one paragraph on parallel runs), one `added` fragment.

## Migration

Nothing to migrate. Without a settings file, or with `max_parallel = 1`, orch runs one job at a time in today's order, uses today's snapshot paths and journals two more fields. A `state.json` with a `running` marker from an older orch is recovered at the first start. An older orch started on a state with `runs` ignores the map; tickets left `in_progress` by a newer orch are then listed as possibly orphaned, as any such ticket is today. A workspace opts in by setting `max_parallel` (and optionally `max_gates`, `memory_reserve_mb`, `cpu_target`) in a profile of its machine's `machine.toml`, and `[tools.<name>] max_parallel` in `orch.toml` where an account limits concurrent runs.
