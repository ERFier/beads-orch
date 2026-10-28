# Design

## Context

The decisions below rely on these facts about the code (`src/beads_orch/loop.py`, `pool.py`, `pipeline.py`, `gitops.py`, `agents.py`, `cli.py`, `journal.py`, ADR-0021, ADR-0026, ADR-0046, ADR-0049, ADR-0052).

- **Scheduler and jobs (ADR-0046).** `loop.run` is a scheduler thread that starts worker threads through `pool.Pool.start`.
  - The scheduler takes over ended jobs in `collect(timeout)`. `collect` is called at least every `SLICE_S = 0.25` s while a job runs: from `drain()` when `max_parallel` is 1, and from `idle_wait` otherwise.
  - Ticket jobs write a `runs` entry in `state.json`. Merge, summary and pipeline jobs do not (`beads-orch-95aq`).
  - ADR-0046 rejected "waiting reasons in `state.json`". Admission publishes its waiting starts in the local file `<data>/pool.json` (atomic rewrite on change, `pool.read_waiting`), and only `orch status` reads it.
- **Existing start lines.**
  - `gitops.run_gate` logs `<tid>: <stage> gate started` for attempt, merge and rerun gates.
  - `agents._run_once` logs `<tid> (<db>): starting <tool>…`.
  - `release_gate` and `run_command` both go through `_gate_once` with the stages `release` and `pipeline`, and log no start.
  - `_step_once` logs only `done`, `waiting` and `held` lines.
  - `_release_steps` runs version (step 1), gate, towncrier and commit (step 2), the merge into `release_branch` (3), the tag (4) and the merge back (5). Steps 3–5 run inside one claim of both target keys (ADR-0052).
- **Pipeline entry.** `e["state"]` is `running` when a step is entered (after `_advance` or a resume) and `waiting` after a `wait` outcome. Waiting steps run again on every tick.
- **Journal.** The journal has three line types:
  - `gate` lines carry `repo`, `stage`, `outcome` and `duration_s` (null when the gate was reused);
  - `agent` lines carry `repo`, `kind`, `tool` and `duration_s`;
  - `pipeline` lines carry `repo`, `step` and `outcome` (`done` or `fail`). Sub-commands such as towncrier are logged as `release:towncrier`.

  `pool.Estimates` rereads the journal only when its size or nanosecond mtime changes.
- **Selection.**
  - `loop.dispatchable(db, rows, paused, paused_until, s, opened, *, quiet)` filters the ready rows: status and hold labels, role and level, paused providers, open sub-tickets and change holds. With `quiet` it logs nothing and leaves the log-once memos alone; `orch status` already calls it that way.
  - `next_ticket` walks the repos in the order of `read_ready()` and returns the first ticket of the first repo with a candidate. That is either a lone candidate (a fast path that also lets a lone epic or review pass the WIP limit) or the head of `flow.order(cands, s, open_rows, expedited, wip)`.
  - `wip()` logs and sets the module global `_WIP`.
  - The scheduler also leaves out tickets it marked "changed nothing, skipped until idle" (`stalled`), tickets whose ended job has not been judged yet, and tickets owned by a job. All three exist only in the memory of `orch run`.
- **Tool.** `kinds.pick_tool(s, db, tid, rc, avoid_family=…)` is pure and creates no ticket entry. Escalation changes the ticket's `role:` label in Beads (`kinds.escalate`), so the role read from the row is already the escalated one.
- **Notifications.** `notify.notify(text, title)` goes to a `notify` hook, to ntfy, or to the log. The pipeline already notifies an unconfirmed close (`_close_needs_confirm`).

Goals:
- every long phase is visible on the console when it starts and while it runs;
- `orch status` shows what `orch run` is doing, with an expected end;
- `orch queue` answers "what runs next" and "why does X wait" from the loop's own rules.

Non-goals:
- estimates for whole tickets or changes (`beads-orch-esx`);
- typed notifications (`beads-orch-qdz1`);
- `runs` entries for every job kind (`beads-orch-95aq`);
- a UI event stream (`beads-orch-izs`).

### Requirement numbers

ADR-0044 Decision 5 puts functional rules into OpenSpec specs. The ADDED requirements get the ids REQ-294 to REQ-301, reserved with `orch-agent ids REQ- --count 8`, and class `spec` in the threat model's Requirement index. The ADR number ADR-0057 is reserved the same way.

| ID | Requirement | Capability |
|---|---|---|
| REQ-294 | Long phases log their start | progress-lines |
| REQ-295 | Running phases log a heartbeat | progress-lines |
| REQ-296 | Estimates come from the journal | progress-lines |
| REQ-297 | Steps and release sub-steps log their start | change-pipeline |
| REQ-298 | The release start is notified | change-pipeline |
| REQ-299 | The current activity is shown | status-report |
| REQ-300 | orch queue shows the dispatch order | dispatch-queue |
| REQ-301 | orch queue shows why tickets wait | dispatch-queue |

## Decisions

### Decision 1: A phase registry in a new module `progress.py`

`progress.phase(subject, what, *, expect=None, announce=True)` is a context manager.
- **On entry** it records a phase for the current thread: subject, what, wall start, monotonic start, estimate, and depth (the number of open phases of the thread).
- **When `announce` is true** it logs `<subject>: <what> started`, plus ` (usually <d>)` when `expect` is a number. `<d>` is `journal.duration_text`.
- **On exit**, also by an exception, it removes the phase.
- **The registry** is a dict keyed by thread ident and guarded by one lock. It is held only to copy or edit the dict, never while logging or writing a file.

Subjects and texts are built by orch from ticket ids, repo names, step names, stages, tools and versions that it has already checked. They pass `flow.one_line` before they are logged or written. Ticket titles and agent output never become a subject.

Rejected:
- **Phases inside `pool.Admission`.** Admission sees only agent runs and gates, and it is installed only in `orch run`. Pipeline steps and release sub-steps would still be missing.
- **Phases in the `runs` entries of `state.json`.** Only ticket jobs have an entry (`beads-orch-95aq`). Writing from worker threads and the scheduler would conflict in the per-entry merge ("saver wins"). ADR-0046 already rejected live progress in `state.json`.
- **Putting it into `util.py` or `pool.py`.** Those modules have other jobs: helpers, and the pool with its admission.

### Decision 2: Which phases exist and which ones announce

| Where | Subject | What | Announce | Estimate key |
|---|---|---|---|---|
| `pipeline._step_once` around `run_step` | `pipeline <db>` | `<step>` | when `e["state"] == "running"` before the step runs | pipeline lines, same repo and step, `done` |
| `_release_steps`, step 1 | `pipeline <db>` | `release: version` | yes | none |
| `_release_steps`, step 2 | `pipeline <db>` | `release: release gate and changelog on <branch>` | yes | gate lines, same repo, stage `release`, `passed` |
| `_release_steps`, step 3 | `pipeline <db>` | `release: merge into <release_branch>` | yes | none |
| `_release_steps`, step 4 | `pipeline <db>` | `release: tag v<version>` | yes | none |
| `_release_steps`, step 5 | `pipeline <db>` | `release: merge back into <base>` | yes | none |
| `gitops._gate_once` (every stage) | `<ticket>` or `<db>` | `<stage> gate` | no | gate lines, same repo and stage, `passed` |
| `agents._run_once` around the process | `<tid>` | `<kind> agent run (<tool>)` | no | agent lines, same repo, kind and tool |

- **Gates and agent runs do not announce.** They keep their existing start lines (`<stage> gate started`, `starting <tool>`), so no existing log line changes.
- **The release gate and the `pipeline` gates of `command:` steps** get their start line from the step or release sub-step around them.
- **Release sub-steps that are already recorded** in `entry.release` are skipped on a resume, as today, and so they log nothing.
- **A waiting step** (state `waiting`) is a silent phase while its function runs, so ticks of a waiting step do not repeat the start line. A step resumed after a hold is `running` again and logs its start once more.
- **No end lines.** Existing result lines already close every phase: `done`/`waiting`/`held` for steps, gate results for gates, the run outcome for agents, and the step's `released v<version>` for the release.

Rejected:
- **An end line for every phase.** For gates and agent runs it would duplicate their result lines.
- **A start line on every tick of a waiting step.** One line every `poll_s` while a human approves is noise.
- **Announcing gates and agent runs again.** That would change existing lines, which tests and supervisors read.

### Decision 3: Heartbeats from the scheduler thread

`progress.beat(now=None)` runs on the scheduler thread, from `collect()` in `loop.run`, so it fires at least every 0.25 s while a job runs. It works on the innermost phase of each thread.
- When that phase's last line, either its start or its previous heartbeat, is at least `HEARTBEAT_S = 300` s old on the monotonic clock, it logs:
  - `<subject>: <what> still running after <d> (since <HH:MM:SS>, usually <d>)`, or
  - `<subject>: <what> still running after <d> (since <HH:MM:SS>, no estimate)`.
- Outer phases are not reported while an inner one runs.
- `beat` never raises: a failure is logged once as `progress: heartbeat failed: <Type>`.
- `now` is injectable, so tests use a fake monotonic clock.

Rejected:
- **A heartbeat thread.** It adds a thread and a shutdown path, and the scheduler already wakes every 0.25 s.
- **A configurable interval** (an `orch.toml` key). The candidate names 5 minutes. A key can follow if the constant turns out wrong.
- **Heartbeats for every open phase.** Two lines per job and interval.
- **Heartbeats from the job threads.** They block in the subprocess.

### Decision 4: Estimates are the journal median

`progress.expected(lines, *, type, repo, match) -> float | None` is pure.
- It takes the last ten lines, from the end of the journal, of the given `type` and `repo` whose fields equal `match` and whose `duration_s` is a finite number above 0.
- With at least three such lines it returns their median, else `None`.
- `match` is one of:
  - `{"step": <step>, "outcome": "done"}` (pipeline);
  - `{"stage": <stage>, "outcome": "passed"}` (gate);
  - `{"kind": <kind>, "tool": <tool>}` (agent).

The lines come from one module-level `pool.Estimates` instance, through a new method `Estimates.lines()`. It returns the cached lines and rereads the journal only when its size or nanosecond mtime changed; `estimate()` now uses it too. With the journal off or unreadable there is no estimate.

Rejected:
- **The mean.** One timed-out gate skews it.
- **Estimates from every run of any repo.** Gates differ by orders of magnitude between repos.
- **A second journal cache in `progress`.** It would be a copy of `pool.Estimates`.
- **Weighting by gate profile.** That is `beads-orch-esx`'s scope.

### Decision 5: `<data>/activity.json` for `orch status`

`progress.install(path)` writes `{"v": 1, "pid": <pid>, "phases": []}`, and `uninstall()` removes the file. `loop.run` calls them next to `pool.install`.
- **While installed**, every phase entry and exit rewrites the file atomically (temporary file and `os.replace`, as in `pool.write_waiting`), but only when its text changes. A heartbeat does not rewrite it.
- **Each phase row** is `{"subject", "what", "depth", "since": <ISO local time with offset>, "expect_s": <number or null>}`, in start order per thread.
- **Without an installed path**, for example in `orch doctor --gate`, phases are only kept in memory.

`orch status`, after the Jobs block, reads the file with a reader that never raises.
- It ignores the file when it is unreadable, when `v` is not 1, or when `loop._pid_alive(pid)` is false, for example after `orch run` was killed.
- It prints `Activity:` and one line per phase, indented two spaces plus two per depth level:
  `<subject>: <what> since <HH:MM> (<elapsed>)`, then `, usually <d>, expected end <HH:MM>` or `, no estimate`.
- Every field passes `flow.one_line`.
- With no phase it prints no block, so the existing status output is unchanged when `orch run` idles or is not running.
- `orch status` writes nothing and starts nothing new.

Rejected:
- **A `state.json` field.** ADR-0046 rejected this for waiting starts, and the reasons are the same: a write per phase, merge conflicts between threads, and growth of a shared contract file.
- **Extending `<data>/pool.json`.** Its rows are admission's waiting starts and `read_waiting` returns them as a list. Changing its shape would mix two writers in one file.
- **Printing `Activity: none`.** It would change every existing status output.

### Decision 6: Pipeline start lines and the release notification

- `_step_once` opens the step phase (Decision 2). Its announce flag is `e["state"] == "running"` and its estimate is the step's pipeline median.
- `_release_steps` opens one phase per sub-step it actually runs. The `branch` is `rel["branch"]` (`<chore>/release-<version>`).
- **The notification.** Right before `release_gate`, it calls `notify(f"pipeline {db}: release {version} started: running the release gate", "orch pipeline")` inside `try/except Exception`. A failure is logged as `pipeline <db>: notification failed: <Type>`, as in `_close_needs_confirm`.
- **When it repeats.** Step 2 runs again only while `rel` has no `commit`, so a step 2 that failed and is resumed repeats the notification once per attempt.

Rejected:
- **Notifying every step start.** That is noise on a phone, and typed per-event settings are `beads-orch-qdz1`.
- **A new hook event** such as `phase_started`. Events and their routing are `beads-orch-qdz1`, and every new event is contract surface.
- **Storing "notified" in `entry.release`.** It would be a new state field to save one repeated message after a failure.

### Decision 7: One lazy generator for the dispatch order

**`loop.dispatch_order`.** `loop.dispatch_order(paused, paused_until, s, ready_by_db, *, open_by_db, quiet=False, skipped=None)` yields `(db, Candidate)` in the order the loop dispatches. For each repo in `ready_by_db` order:
1. it calls `dispatchable(…, quiet=quiet, skipped=skipped)`;
2. it applies the lone-candidate fast path or `flow.order`, exactly as `next_ticket` does today;
3. it yields that repo's list before reading the next repo.

**The WIP check.** `wip()` stays inside it. With `quiet` it neither logs nor touches `_WIP`.

**`next_ticket`.** It keeps its signature and its `held` short-cut, and returns the first item of `dispatch_order(…)` or `(None, None, None)`. Because the generator is lazy, the loop makes the same `bd` calls in the same order as today.

**The `skipped` collector.** `dispatchable` gains `skipped: list[tuple[str, str, str]] | None = None`. When it is a list, each filtered row appends `(id, reason, detail)` with one of these reasons:

| Reason | Detail |
|---|---|
| `label` | the hold label |
| `not-open` | the status |
| `provider-paused` | `<provider> until <time>, …` |
| `sub-tickets` | the first 20 ids |
| `change-held` | the hold reason of `held_change` |

Rows without a role of this level append nothing, since they are not orch's. The loop passes `None`, so nothing changes for it.

**Rows that `flow.order` drops** under the WIP limit are the candidates that are not in the result. `orch queue` reports them as `wip` with the detail `<n>/<limit> in review or merge`.

Rejected:
- **A second selection in `cli.py`.** The candidate forbids a second copy of the rules, and it would drift.
- **Returning a full list from `next_ticket`.** Each pass would read the open tickets of every repo, which adds `bd` calls to the loop.
- **Calling `next_ticket` repeatedly while removing picks.** It logs, writes `_WIP` and `_HELD`, and needs `bd` calls per pick.

### Decision 8: `orch queue`

`orch queue [--repo DB] [--all] [--json]` is a read-only command.

**What it reads.**
- `load_state()` and `read_ready()`, or `ready(DB)` with `--repo`, where an unknown repo exits 2 with the list of repos;
- `open_issues` per repo;
- the pauses (`pause_entries`, `dispatch_pause`);
- the schedule hold (`schedule.current()` after `schedule.load` of the settings, as `orch status` does);
- `q_all()`;
- `state.runs(s)`.

**What it writes.** Nothing: no `save_state`, no `orch.lock`, no `bd` write, no hook, no notification. It calls `dispatch_order(…, quiet=True, skipped=…)`.

**Next.** Per repo, the yielded candidates are numbered from 1. Each line is `<n>. <id> <role> <tool>: <reasons>`.
- `<tool>` is `kinds.pick_tool(s, db, id, rc, avoid_family=review_avoid_family(s, db, rc, impl))`, where `impl` is the reviewed ticket from `s["reviews"]` for review kinds. It is `-` for `AGENTLESS_KINDS`, and `no tool` when the result is `None`.
- `<reasons>` is `expedited <mark id>` when `flow.expedite_rank` is below the number of marks, then `stage <name>` (`flow.STAGES`), then `bd ready #<k>`, where `k` is the row's 1-based index in `bd ready`.

**Header lines.** An active dispatch pause prints `dispatch paused by <by> until <until>: nothing starts`, and a schedule hold on `tickets` prints `tickets held by schedule: nothing starts`. Both come before the order, which is still shown.

**`--all`.** After the order, it prints `Waiting:` with one line `<id> <role>: <reason text>` per open ticket that has a role of this repo's level and is not in the order. The first reason that applies wins:
1. a `skipped` entry from `dispatchable`;
2. `wip`;
3. `in progress` (with `job <id>` when a `runs` entry names it);
4. `waiting for an answer <question id> (<answerer>)`, for an open question that blocks it;
5. `blocked by <ids>` (`beads.open_blockers`);
6. `not ready in Beads`.

**`--json`.** It prints `{"v": 1, "held": null | {"by", "until", "reason"} | {"schedule": "tickets"}, "repos": [{"repo", "next": [{"id", "role", "tool", "stage", "expedited", "position"}], "waiting": [{"id", "role", "reason", "detail"}]}]}`. The `reason` values are `label`, `not-open`, `provider-paused`, `sub-tickets`, `change-held`, `wip`, `in-progress`, `question`, `blocked` and `not-ready`; `waiting` is filled only with `--all`.

**Escaping.** Ids, roles, tools and details pass `flow.one_line` in text output. Ticket titles are not printed.

**Limitation.** The in-memory sets of a running `orch run` (stalled tickets, unjudged ended jobs, owned keys) are not visible. A ticket the loop skips for one of them is shown in the order, and the docs say so. The candidate's "awaiting merge" and "in review" are the `label` reasons `ready-to-merge` and `awaiting-review`.

Rejected:
- **A `--watch` mode.** That belongs to the UI (`beads-orch-izs`).
- **Printing titles.** Ticket text is untrusted, and the id is enough to look it up.
- **Reading the in-memory sets through a socket or file.** That adds a new interface for a rare case.
- **Taking `orch.lock`.** `orch queue` must work while `orch run` runs.

## Invariants

- **No push, tag, merge or shell.** The only new subprocesses are `bd` reads in `orch queue`. `orch status` starts no new process.
- **Branches move only through `merge_into`.** The release sub-steps keep their order, their claim (ADR-0052) and their checks. A phase only wraps them.
- **A plugin hook can never stop the loop.** No hook event is added. A `notify` hook is called through `notify`, whose `emit` catches errors, and the release step catches every exception of `notify` as well. `beat` and the activity-file writer catch their own errors, so a failing write never stops a job.
- **Agent output and ticket text never become code, arguments or log subjects.** Subjects come from checked ids, configured names and orch's own step names. Every printed field passes `flow.one_line`.
- **Contract files keep their shape.** `state.json`, `orch.toml`, result files and the journal are unchanged. `<data>/activity.json` is local, written only by `orch run` and read only by `orch status`, like `<data>/pool.json`.

## Risks / Trade-offs

- **A stale activity file after a kill.** It is ignored once the pid is dead. A reused pid of another process could show old phases until the next `orch run` starts and rewrites the file. Accepted, because `orch status` already relies on pids in the same way for orphan checks.
- **Estimates of a changed gate.** After a repo's gate becomes slower, the median lags by up to ten runs. It is labelled "usually", not a promise.
- **`orch queue` and the loop can differ for a moment.** The loop's in-memory sets and a `bd` change between reads can make them differ. The order shown is "what the loop would pick now from Beads and the state".
- **More log lines.** About one start line per pipeline step and release sub-step, and at most one heartbeat per job every 5 minutes.

## Migration Plan

None. The activity file is created by the next `orch run`, and `orch queue` needs no setup.

## Open Questions

None.
