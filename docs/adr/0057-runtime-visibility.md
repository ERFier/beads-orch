# ADR-0057: Runtime visibility — progress lines, the current activity and `orch queue`

Status: Accepted · Date: 2026-10-28 · Candidates `beads-orch-6fmj`, `beads-orch-clsm` · Spec `openspec/changes/runtime-visibility` · Builds on ADR-0046 (`<data>/pool.json`, the scheduler's `collect`), ADR-0021 (dispatch order) and ADR-0026 (Decision 6, release sub-steps)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0132](0132-read-model.md) (D7, D8): orch queue built from read model (dispatchable + order_ready), running-ancestor filter.

## Context

- **Long silences on the console** (candidate `beads-orch-6fmj`). On 2026-10-20 the console of `orch run` printed `pipeline <repo>: rank done` at 20:32:52 and then nothing for 13 minutes, until `release done: released v0.19.0` at 20:45:47, while the release step ran its full gate. The same run had 53 s of silence before `command:install ... done`.
- **The code has no start line for steps or release phases.**
  - `pipeline._step_once` logs only the outcome of a step (`<step> done`, `<step> waiting: …`, `held at <step>: …`).
  - `_release_steps` logs nothing between its sub-steps (version, release gate and towncrier, merge into the release branch, tag, merge back), except the wait for the merge queue (ADR-0052).
  - `gitops.release_gate` and `run_command` (the `command:` steps and `version_command`) both go through `_gate_once` with the stages `release` and `pipeline` and log no start line. Attempt, merge and rerun gates log `<tid>: <stage> gate started` (`gitops.run_gate`); agent runs log `<tid> (<db>): starting <tool>…` (`agents._run_once`).
  - Nothing is logged while a phase runs, however long it takes.
- **`orch status` cannot show what `orch run` is doing.** The Jobs block reads `runs` from `state.json`. Only ticket jobs write a `runs` entry (merge, summary and pipeline jobs do not, `beads-orch-95aq`), and its `step` and `what` fields are written only around a merge (`kinds._merge_with_marker`). The journal (`runs.jsonl`) holds the durations of past gates, agent runs and pipeline steps, but no view uses them for the run in progress.
- **No view shows the dispatch queue** (candidate `beads-orch-clsm`, 2026-10-22). `orch status` prints stage counts, not which ticket starts next or why another one waits. `bd ready` does not know orch's own filters in `loop.dispatchable`, `loop.next_ticket` and `flow.order` (hold labels, open sub-tickets, change holds, paused providers, the dispatch pause, the WIP limit, expedite marks, stages). A supervisor answers "what runs next" and "why has X not started" by reading the console and the code.

This ADR takes the candidates `beads-orch-6fmj` and `beads-orch-clsm`.

Code facts the decisions rely on (`src/beads_orch/loop.py`, `pool.py`, `pipeline.py`, `gitops.py`, `agents.py`, `cli.py`, `journal.py`; ADR-0021, ADR-0026, ADR-0046, ADR-0049, ADR-0052):

- **Scheduler and jobs (ADR-0046).** `loop.run` is a scheduler thread that starts worker threads through `pool.Pool.start`. It takes over ended jobs in `collect(timeout)`, which is called at least every `SLICE_S = 0.25` s while a job runs: from `drain()` when `max_parallel` is 1, and from `idle_wait` otherwise. ADR-0046 rejected "waiting reasons in `state.json`"; admission publishes its waiting starts in the local file `<data>/pool.json` (atomic rewrite on change, `pool.read_waiting`), and only `orch status` reads it.
- **Release sub-steps (ADR-0026 Decision 6, ADR-0052).** `_release_steps` runs version (step 1), gate, towncrier and commit (step 2), the merge into `release_branch` (3), the tag (4) and the merge back (5). Steps 3–5 run inside one claim of both target keys. Sub-steps already recorded in `entry.release` are skipped on a resume.
- **Pipeline entry.** `e["state"]` is `running` when a step is entered (after `_advance` or a resume) and `waiting` after a `wait` outcome. Waiting steps run again on every tick.
- **Journal.** `gate` lines carry `repo`, `stage`, `outcome` and `duration_s` (null when the gate was reused); `agent` lines carry `repo`, `kind`, `tool` and `duration_s`; `pipeline` lines carry `repo`, `step` and `outcome` (`done` or `fail`), sub-commands such as towncrier as `release:towncrier`. `pool.Estimates` rereads the journal only when its size or nanosecond mtime changes.
- **Selection.** `loop.dispatchable(db, rows, paused, paused_until, s, opened, *, quiet)` filters the ready rows (status and hold labels, role and level, paused providers, open sub-tickets, change holds); with `quiet` it logs nothing and leaves the log-once memos alone, as `orch status` already uses it. `next_ticket` walks the repos in `read_ready()` order and returns the first ticket of the first repo with a candidate: a lone candidate (a fast path that also lets a lone epic or review pass the WIP limit) or the head of `flow.order(cands, s, open_rows, expedited, wip)`. `wip()` logs and sets the module global `_WIP`. The scheduler also skips tickets it marked `stalled`, tickets whose ended job is not judged yet, and tickets owned by a job; all three exist only in the memory of `orch run`.
- **Tool.** `kinds.pick_tool(s, db, tid, rc, avoid_family=…)` is pure and creates no ticket entry. Escalation changes the ticket's `role:` label in Beads, so the role read from the row is already the escalated one.
- **Notifications.** `notify.notify(text, title)` goes to a `notify` hook, to ntfy, or to the log. The pipeline already notifies an unconfirmed close (`_close_needs_confirm`).

Goals: every long phase is visible on the console when it starts and while it runs; `orch status` shows what `orch run` is doing, with an expected end; `orch queue` answers "what runs next" and "why does X wait" from the loop's own rules.

Non-goals: estimates for whole tickets, epics or changes (`beads-orch-esx`); typed notification events and per-event settings (`beads-orch-qdz1`); `runs` entries for merge, summary and pipeline jobs (`beads-orch-95aq`); a machine-readable `orch status --json` and an event stream for a UI (`beads-orch-izs`); a configurable heartbeat interval. These four candidates stay open and build on this ADR.

### Requirement numbers

ADR-0044 Decision 5: functional rules go to OpenSpec specs. The ADDED requirements have the ids REQ-294 to REQ-301, reserved with `orch-agent ids REQ- --count 8` for this change, and class `spec` in the Requirement index of `docs/security/threat-model.md`. ADR-0057 was reserved the same way. `progress-lines` and `dispatch-queue` are new capabilities; `change-pipeline` and `status-report` gain requirements. No new risk id.

| ID | Class | Requirement | Capability |
|---|---|---|---|
| REQ-294 | `spec` | Long phases log their start | `progress-lines` |
| REQ-295 | `spec` | Running phases log a heartbeat | `progress-lines` |
| REQ-296 | `spec` | Estimates come from the journal | `progress-lines` |
| REQ-297 | `spec` | Steps and release sub-steps log their start | `change-pipeline` |
| REQ-298 | `spec` | The release start is notified | `change-pipeline` |
| REQ-299 | `spec` | The current activity is shown | `status-report` |
| REQ-300 | `spec` | orch queue shows the dispatch order | `dispatch-queue` |
| REQ-301 | `spec` | orch queue shows why tickets wait | `dispatch-queue` |

## Decision

### 1. A phase registry in a new module `progress.py` (REQ-294, REQ-295)

`progress.phase(subject, what, *, expect=None, announce=True)` is a context manager.

- **On entry** it records a phase for the current thread: subject, what, wall start, monotonic start, estimate and depth (the number of open phases of the thread).
- **When `announce` is true** it logs `<subject>: <what> started`, plus ` (usually <d>)` when `expect` is a number. `<d>` is `journal.duration_text(expect)` (for example `12m00s`); every `<d>` in this ADR is that text.
- **On exit**, also by an exception, it removes the phase.
- **The registry** is a dict keyed by thread ident and guarded by one `threading.Lock`. The lock is held only to copy or edit the dict, never while logging or writing a file.

Subjects and texts are built by orch from ticket ids, repo names, step names, stages, tools and versions it has already checked. They pass `flow.one_line` before they are logged or written. Ticket titles and agent output never become a subject.

Rejected:

- **Phases inside `pool.Admission`.** Admission sees only agent runs and gates, and it is installed only in `orch run`; pipeline steps and release sub-steps would still be missing.
- **Phases in the `runs` entries of `state.json`.** Only ticket jobs have an entry (`beads-orch-95aq`); writes from worker threads and the scheduler would conflict in the per-entry merge ("saver wins"); ADR-0046 already rejected live progress in `state.json`.
- **Putting it into `util.py` or `pool.py`.** Those modules have other jobs: helpers, and the pool with its admission.

### 2. Which phases exist and which ones announce (REQ-294, REQ-295)

| Where | Subject | What | Announce | Estimate (Decision 4) |
|---|---|---|---|---|
| `pipeline._step_once` around `run_step` | `pipeline <db>` | `<step>` | when `e["state"] == "running"` before the step runs | `pipeline` lines, same repo and step, `outcome` `done` |
| `_release_steps`, step 1 | `pipeline <db>` | `release: version` | yes | none |
| `_release_steps`, step 2 | `pipeline <db>` | `release: release gate and changelog on <branch>` | yes | `gate` lines, same repo, stage `release`, `outcome` `passed` |
| `_release_steps`, step 3 | `pipeline <db>` | `release: merge into <release_branch>` | yes | none |
| `_release_steps`, step 4 | `pipeline <db>` | `release: tag v<version>` | yes | none |
| `_release_steps`, step 5 | `pipeline <db>` | `release: merge back into <base>` | yes | none |
| `gitops._gate_once` (every stage), after admission | `<ticket>` or `<db>` | `<stage> gate` | no | `gate` lines, same repo and stage, `outcome` `passed` |
| `agents._run_once` around the process | `<tid>` | `<kind> agent run (<tool>)` | no | `agent` lines, same repo, kind and tool |

- **Gates and agent runs do not announce.** They keep their existing start lines (`<stage> gate started`, `starting <tool>`), so no existing log line changes.
- **The release gate and the `pipeline` gates of `command:` steps** get their start line from the step or release sub-step around them.
- **Release sub-steps already recorded** in `entry.release` are skipped on a resume, as today, and log nothing.
- **A waiting step** (state `waiting`) is a silent phase while its function runs, so ticks of a waiting step do not repeat the start line. A step resumed after a hold is `running` again and logs its start once more.
- **No end lines.** Existing result lines close every phase: `done`/`waiting`/`held` for steps, gate results for gates, the run outcome for agents, and the step's `released v<version>` for the release.

Rejected:

- **An end line for every phase.** For gates and agent runs it duplicates their result lines.
- **A start line on every tick of a waiting step.** One line every `poll_s` while a human approves is noise.
- **Announcing gates and agent runs again.** It changes existing lines, which tests and supervisors read.

### 3. Heartbeats from the scheduler thread (REQ-295)

`progress.beat(now=None)` runs on the scheduler thread, called from `collect()` in `loop.run` before it waits, so it fires at least every 0.25 s while a job runs. It works on the innermost phase of each thread.

- When that phase's last line (its start, announced or not, or its previous heartbeat) is at least `HEARTBEAT_S = 300` s old on the monotonic clock, it logs
  - `<subject>: <what> still running after <d> (since <HH:MM:SS>, usually <d>)`, or
  - `<subject>: <what> still running after <d> (since <HH:MM:SS>, no estimate)`.
- Outer phases are not reported while an inner one runs.
- `beat` never raises: a failure is logged once as `progress: heartbeat failed: <Type>` and `beat` returns.
- `now` is an injectable monotonic reading, so tests use a fake clock. `HEARTBEAT_S` is a module constant, not configuration.

Rejected:

- **A heartbeat thread.** It adds a thread and a shutdown path; the scheduler already wakes every 0.25 s.
- **A configurable interval** (an `orch.toml` key). The candidate names 5 minutes; a key can follow if the constant turns out wrong.
- **Heartbeats for every open phase.** Two lines per job and interval.
- **Heartbeats from the job threads.** They block in the subprocess.

### 4. Estimates are the journal median (REQ-296)

`progress.expected(lines, *, type, repo, match) -> float | None` is pure.

- It takes, from the end of `lines`, the last ten lines of the given `type` and `repo` whose fields equal every item of `match` and whose `duration_s` is a finite number above 0.
- With at least three such lines it returns their median (`statistics.median`), else `None`.
- `match` is one of `{"step": <step>, "outcome": "done"}` (pipeline), `{"stage": <stage>, "outcome": "passed"}` (gate) and `{"kind": <kind>, "tool": <tool>}` (agent).

The lines come from one module-level `pool.Estimates` instance in `progress`, created on the first call of `progress.estimate` (so `C` is loaded by then), through a new method `Estimates.lines()`. It returns the cached lines and rereads the journal only when its size or nanosecond mtime changed; `Estimates.estimate()` uses it, with unchanged results. With the journal off or unreadable there is no estimate.

Rejected:

- **The mean.** One timed-out gate skews it.
- **Estimates from every run of any repo.** Gates differ by orders of magnitude between repos.
- **A second journal cache in `progress`.** It would copy `pool.Estimates`.
- **Weighting by gate profile.** That is `beads-orch-esx`'s scope.

### 5. `<data>/activity.json` for `orch status` (REQ-299)

`progress.install(path)` writes `{"v": 1, "pid": <pid>, "phases": []}`, and `progress.uninstall()` removes the file. `loop.run` calls `install(C.data / "activity.json")` next to `pool.install` and `uninstall()` in the same `finally` as `pool.uninstall`.

- **While installed**, every phase entry and exit rewrites the file atomically (temporary file in the same directory and `os.replace`, as `pool.write_waiting`), but only when its text changes. A heartbeat does not rewrite it.
- **Each phase row** is `{"subject", "what", "depth", "since": <ISO local time with offset>, "expect_s": <number or null>}`, rows of one thread in start order.
- **Without an installed path**, for example in `orch doctor --gate`, phases are kept in memory only.
- **A failing write** is logged once as `progress: activity file not written: <Type>` and never stops the phase or the job.

The file is not a `state.json` field; it is a local file like `<data>/pool.json`.

`orch status`, after the Jobs block, calls `progress.read_activity(C.data / "activity.json")`, which never raises.

- It returns `[]` when the file is missing or unreadable, is not valid JSON, `v` is not 1, or the pid it names is not alive (for example after `orch run` was killed).
- `orch status` prints `Activity:` and one line per phase, indented two spaces plus two per depth level: `<subject>: <what> since <HH:MM> (<elapsed>)`, then `, usually <d>, expected end <HH:MM>` or `, no estimate`.
- Every field passes `flow.one_line`.
- With no phase it prints no block, so the existing status output is unchanged when `orch run` idles or does not run.
- `orch status` writes nothing and starts no new process.

**Liveness check (decided here).** `progress` must not import `loop` (dependency direction, see "Module placement"). `read_activity(path, *, alive=util.pid_alive)` takes the check as a keyword argument whose default is `util.pid_alive`, the same check as `loop._pid_alive` plus its guard against out-of-range ids. `cli` passes nothing; tests pass a stand-in. The design's wording "`loop._pid_alive(pid)` is false" is met by this function.

Rejected:

- **A `state.json` field.** ADR-0046 rejected it for waiting starts for the same reasons: a write per phase, merge conflicts between threads, growth of a shared contract file.
- **Extending `<data>/pool.json`.** Its rows are admission's waiting starts and `read_waiting` returns them as a list; changing its shape would mix two writers in one file.
- **Printing `Activity: none`.** It would change every existing status output.

### 6. Pipeline start lines and the release notification (REQ-297, REQ-298)

- `_step_once` opens the step phase of Decision 2. Its announce flag is `e["state"] == "running"`; its estimate is the step's pipeline median.
- `_release_steps` opens one phase per sub-step it actually runs. `<branch>` is `rel["branch"]` (`<chore>/release-<version>`). Steps 3–5 stay inside the existing claim of ADR-0052; a phase only wraps them.
- **The notification.** Right before `release_gate`, it calls `notify(f"pipeline {db}: release {version} started: running the release gate", "orch pipeline")` inside `try/except Exception`. A failure is logged as `pipeline <db>: notification failed: <Type>`, as in `_close_needs_confirm`, and does not change the step's outcome.
- **When it repeats.** Step 2 runs again only while `rel` has no `commit`, so a step 2 that failed and is resumed repeats the notification once per attempt.

Rejected:

- **Notifying every step start.** Noise on a phone; typed per-event settings are `beads-orch-qdz1`.
- **A new hook event** such as `phase_started`. Events and their routing are `beads-orch-qdz1`, and every new event is contract surface.
- **Storing "notified" in `entry.release`.** A new state field to save one repeated message after a failure.

### 7. One lazy generator for the dispatch order (REQ-300, REQ-301)

**`loop.dispatch_order`.** `dispatch_order(paused, paused_until, s, ready_by_db, *, open_by_db, quiet=False, skipped=None)` yields `(db, Candidate)` in the order the loop dispatches. For each repo in `ready_by_db` order it

1. calls `dispatchable(…, quiet=quiet, skipped=skipped)`;
2. applies the lone-candidate fast path or `flow.order`, exactly as `next_ticket` does today;
3. yields that repo's list before reading the next repo.

**The WIP check.** `wip()` stays inside it. With `quiet` it neither logs nor touches `_WIP`; `_HELD`, `_CHANGE_HELD` and `_WAITING` are left unchanged as well.

**`next_ticket`.** It keeps its signature and its `held` short-cut, and returns the first item of `dispatch_order(…)` or `(None, None, None)`. Because the generator is lazy, the loop makes the same `bd` calls in the same order as today.

**The `skipped` collector.** `dispatchable` gains `skipped: list[tuple[str, str, str]] | None = None`. When it is a list, each filtered row appends `(id, reason, detail)`:

| Reason | Detail |
|---|---|
| `label` | the hold label |
| `not-open` | the status |
| `provider-paused` | `<provider> until <time>, …` |
| `sub-tickets` | the first 20 ids |
| `change-held` | the hold reason of `held_change` |

Rows without a role of this level append nothing, since they are not orch's. The loop passes `None`, so nothing changes for it.

**Rows that `flow.order` drops** under the WIP limit are the candidates not in its result; `orch queue` reports them as `wip` with the detail `<n>/<limit> in review or merge`.

Rejected:

- **A second selection in `cli.py`.** The candidate forbids a second copy of the rules, and it would drift.
- **Returning a full list from `next_ticket`.** Each pass would read the open tickets of every repo, adding `bd` calls to the loop.
- **Calling `next_ticket` repeatedly while removing picks.** It logs, writes `_WIP` and `_HELD`, and needs `bd` calls per pick.

### 8. `orch queue` (REQ-300, REQ-301)

`orch queue [--repo DB] [--all] [--json]` is a new read-only command.

**What it reads.** `load_state()` and `read_ready()`, or `ready(DB)` with `--repo` (an unknown repo exits 2 with the list of repos); `open_issues` per repo; the pauses (`pause_entries`, `dispatch_pause`); the schedule hold (`schedule.current()` after `schedule.load` of the settings, as `orch status` does); `q_all()`; `state.runs(s)`.

**What it writes.** Nothing: no `save_state`, no `orch.lock`, no `bd` write, no hook, no notification. It calls `dispatch_order(…, quiet=True, skipped=…)`.

**Next.** Per repo, the yielded candidates are numbered from 1. Each line is `<n>. <id> <role> <tool>: <reasons>`.

- `<tool>` is `kinds.pick_tool(s, db, id, rc, avoid_family=review_avoid_family(s, db, rc, impl))`, where `impl` is the reviewed ticket from `s["reviews"]` for review kinds; `-` for `AGENTLESS_KINDS`; `no tool` when the result is `None`.
- `<reasons>` is `expedited <mark id>` when `flow.expedite_rank` is below the number of marks, then `stage <name>` (`flow.STAGES`), then `bd ready #<k>`, `k` being the row's 1-based index in `bd ready`.

**Header lines.** An active dispatch pause prints `dispatch paused by <by> until <until>: nothing starts`; a schedule hold on `tickets` prints `tickets held by schedule: nothing starts`. Both come before the order, which is still shown.

**`--all`.** After the order, it prints `Waiting:` with one line `<id> <role>: <reason text>` per open ticket that has a role of this repo's level and is not in the order. The first reason that applies wins:

1. a `skipped` entry from `dispatchable`;
2. `wip`;
3. `in progress` (with `job <id>` when a `runs` entry names it);
4. `waiting for an answer <question id> (<answerer>)`, for an open question that blocks it;
5. `blocked by <ids>` (`beads.open_blockers`);
6. `not ready in Beads`.

**`--json`.** It prints one document:

```json
{"v": 1,
 "held": null,
 "repos": [{"repo": "app",
            "next": [{"id": "app-1", "role": "impl", "tool": "claude", "stage": "impl",
                      "expedited": false, "position": 1}],
            "waiting": [{"id": "app-2", "role": "impl", "reason": "blocked", "detail": "app-1"}]}]}
```

`held` is `null`, `{"by", "until", "reason"}` (dispatch pause) or `{"schedule": "tickets"}`. The `reason` values are `label`, `not-open`, `provider-paused`, `sub-tickets`, `change-held`, `wip`, `in-progress`, `question`, `blocked` and `not-ready`; `waiting` is filled only with `--all`.

**Escaping.** Ids, roles, tools and details pass `flow.one_line` in text output. Ticket titles are not printed.

**Limitation.** The in-memory sets of a running `orch run` (stalled tickets, unjudged ended jobs, owned keys) are not visible; a ticket the loop skips for one of them is shown in the order, and the docs say so. The candidate's "awaiting merge" and "in review" are the `label` reasons `ready-to-merge` and `awaiting-review`.

Rejected:

- **A `--watch` mode.** That belongs to the UI (`beads-orch-izs`).
- **Printing titles.** Ticket text is untrusted; the id is enough to look it up.
- **Reading the in-memory sets through a socket or file.** A new interface for a rare case.
- **Taking `orch.lock`.** `orch queue` must work while `orch run` runs.

### Module placement

`progress.py` is a new module beside `pool`. It imports the standard library, `pool` (`Estimates`), `journal` (`duration_text`), `flow` (`one_line`) and `util` (`log`, `pid_alive`), never `loop`, `pipeline`, `gitops`, `agents`, `kinds`, `cli`, `schedule` or `config` at module level. It is imported by `loop`, `pipeline`, `gitops`, `agents` and `cli`. None of its imports imports any of its users, so the direction `journal` ← `pool` ← `progress` ← `gitops`/`agents`/`pipeline`/`loop`/`cli` holds. `agentcli` reaches it through `cli` → `gitops`, which is safe because it imports no `schedule`.

### Compatibility

Added contract surface: the CLI command `orch queue` with the options `--repo`, `--all` and `--json`, and its JSON document (`"v": 1`); the local file `<data>/activity.json`, which is not a state field; the module `progress.py`; the log lines of REQ-294, REQ-295 and REQ-297 and the notification of REQ-298.

The change is not BREAKING for `orch.toml`, `state.json`, result files or the journal. It adds no `orch.toml` key, `machine.toml` key, `state.json` field, result-file field, journal field, hook event, kind, label, prompt placeholder or dependency. Existing log lines and the existing `orch status` blocks keep their text. No bundled prompt changes, because agents never see these lines. `tests/fakes/` is unchanged; one `added` changelog fragment (`changelog.d/+runtime-visibility.added.md`).

## Invariants

- **No push, tag, merge or shell.** The only new subprocesses are `bd` reads in `orch queue`; `orch status` starts no new process.
- **Branches move only through `merge_into`.** The release sub-steps keep their order, their claim (ADR-0052) and their checks; a phase only wraps them.
- **A plugin hook can never stop the loop.** No hook event is added. A `notify` hook is called through `notify`, whose `emit` catches errors, and the release step catches every exception of `notify` as well. `beat` and the activity-file writer catch their own errors, so a failing write never stops a job.
- **Agent output and ticket text never become code, arguments or log subjects.** Subjects come from checked ids, configured names, orch's own step names, stages, tool names and versions. Every printed field passes `flow.one_line`.
- **Contract files keep their shape.** `state.json`, `orch.toml`, result files and the journal are unchanged. `<data>/activity.json` is local, written only by `orch run` and read only by `orch status`, like `<data>/pool.json`.

## Consequences and risks

| Risk | Treatment |
|---|---|
| **A stale activity file after a kill.** A reused pid of another process could show old phases until the next `orch run` rewrites the file. | Ignored once the pid is dead. Accepted: `orch status` already relies on pids the same way for orphan checks. |
| **Estimates of a changed gate.** After a repo's gate becomes slower, the median lags by up to ten runs. | Labelled "usually", not a promise. |
| **`orch queue` and the loop differ for a moment.** The loop's in-memory sets and a `bd` change between reads can make them differ. | The order shown is "what the loop would pick now from Beads and the state"; the docs name the limitation. |
| **More log lines.** | About one start line per pipeline step and release sub-step, and at most one heartbeat per job every 5 minutes. |
| **A refactor of `next_ticket` changes the loop's picks or `bd` calls.** | `dispatch_order` is lazy and `next_ticket` takes its first item; the existing order tests stay unchanged and a test counts the `open_issues` calls. |

Security (the threat-model assessment is a separate ticket of the security architect):

- `<data>/activity.json` is a new local data store in the same zone as `<data>/pool.json`: written only by `orch run` (atomic rewrite at phase start and end, emptied at start, removed at end), read only by `orch status` while the pid it names is alive, holding no ticket or agent text. The ADR ticket adds this sentence to the ADR-0046 trust-zone paragraph of the threat model, marked "(amended by ADR-0057)".
- `orch queue` only reads; it prints ids, roles, tools and reason details through `flow.one_line`, never titles.
- REQ-294 to REQ-301 are `spec` requirements; no `security` REQ and no new `R-` id.

## Implementation guidance

### `src/beads_orch/progress.py` (new; Decisions 1, 3, 4, 5)

```python
HEARTBEAT_S = 300


@dataclass
class Phase:
    subject: str
    what: str
    depth: int
    since: datetime  # wall clock, local time with offset
    started: float  # time.monotonic()
    expect: float | None
    last_line: float  # monotonic time of the start or the last heartbeat


@contextmanager
def phase(
    subject: str, what: str, *, expect: float | None = None, announce: bool = True
) -> Iterator[None]: ...
def beat(now: float | None = None) -> None: ...
def expected(
    lines: Iterable[dict], *, type: str, repo: str, match: Mapping[str, object]
) -> float | None: ...
def estimate(type: str, repo: str, match: Mapping[str, object]) -> float | None: ...
def install(path: Path) -> None: ...
def uninstall() -> None: ...
def read_activity(path: Path, *, alive: Callable[[int], bool] = util.pid_alive) -> list[dict]: ...
```

- Registry: `_phases: dict[int, list[Phase]]` keyed by `threading.get_ident()`, `_lock = threading.Lock()`, `_path: Path | None`, `_last_text: str | None`.
- `estimate` returns `None` when the journal is off; it never raises.
- Write the file with `tempfile.NamedTemporaryFile(dir=path.parent, delete=False)` and `os.replace`, skipping the write when the text equals `_last_text`.

### `src/beads_orch/pool.py` (Decision 4)

- `Estimates.lines() -> list[dict]`: the reread logic of today's `estimate` moved into it; `estimate` calls `lines()`.

### `src/beads_orch/loop.py` (Decisions 3, 5, 7)

- `progress.install(C.data / "activity.json")` next to `pool.install`; `progress.uninstall()` in the same `finally`.
- `collect(timeout)`: `progress.beat()` before it waits.
- `dispatch_order(paused, paused_until, s, ready_by_db, *, open_by_db, quiet=False, skipped=None) -> Iterator[tuple[str, Candidate]]`; `dispatchable(..., skipped: list[tuple[str, str, str]] | None = None)`; `next_ticket` returns the first item.

### `src/beads_orch/gitops.py`, `src/beads_orch/agents.py` (Decision 2)

- `_gate_once`: `with progress.phase(ticket or db, f"{stage} gate", expect=progress.estimate("gate", db, {"stage": stage, "outcome": "passed"}), announce=False):` around the gate process, after admission.
- `_run_once`: `with progress.phase(tid, f"{kind} agent run ({tool})", expect=progress.estimate("agent", db, {"kind": kind, "tool": tool}), announce=False):` around the agent process.

### `src/beads_orch/pipeline.py` (Decisions 2, 6)

- `_step_once`: `with progress.phase(f"pipeline {db}", step, expect=progress.estimate("pipeline", db, {"step": step, "outcome": "done"}), announce=e["state"] == "running"):` around `run_step`.
- `_release_steps`: one phase per sub-step it runs, texts of Decision 2; the notification of Decision 6 right before `release_gate`.

### `src/beads_orch/cli.py` (Decisions 5, 8)

- `cmd_status`: the `Activity:` block after the Jobs block.
- `cmd_queue` with its parser entry, help texts for the command and every option, and bash completion (the command name, repo names for `--repo`).

### Tests (offline; `tests/fakes/` unchanged; no new e2e test; injected clocks, no wall-clock assertions)

- REQ-294, REQ-295, REQ-296, REQ-299 (file), unit, new `tests/unit/test_progress.py`: `test_req294_phase_announces`, `test_req295_heartbeat`, `test_req296_expected`, `test_activity_file`; `tests/unit/test_pool.py`: `lines()` rereads only after a size or mtime change. Expected texts are built with `journal.duration_text` (the "12 min" and "5 min" of tasks.md 2.1 stand for `12m00s` and `5m00s`).
- REQ-295, integration, `tests/integration/test_pool_loop.py`: `test_req295_loop_beats_and_publishes`.
- REQ-297, REQ-298, integration: `test_req297_release_start_lines`, `test_req298_release_notification` (`tests/integration/test_pipeline_release.py`), `test_req297_command_step_start_line` (`tests/integration/test_pipeline_command.py`).
- REQ-299, integration, `tests/integration/test_req_status_text.py`: `test_req299_activity_block`, `test_req299_no_activity`.
- REQ-300, REQ-301, unit, `tests/unit/test_req_flow_order.py`: `test_req300_dispatch_order_lazy`, `test_req300_quiet_order`, `test_req301_skipped_reasons`.
- REQ-300, REQ-301, integration, new `tests/integration/test_queue_cli.py`: `test_req300_queue_order`, `test_req300_queue_matches_loop`, `test_req300_queue_header`, `test_req300_queue_read_only`, `test_req301_queue_all_reasons`, `test_req301_queue_json`; `tests/unit/test_cli_help.py` covers `queue`.
- No existing test changes its expectations.

### Docs

`docs/architecture.md` (module map row `progress.py`, `Estimates.lines()` in the `pool.py` row, the dependency-direction paragraph per "Module placement", data-file row `<data>/activity.json`, the loop section, the CLI list), `docs/extending.md` (the `Activity:` block, a new `orch queue` section with the limitation of Decision 8, the new log lines and the release notification), `changelog.d/+runtime-visibility.added.md`.

## Migration

None for workspaces. The activity file is created by the next `orch run`, and `orch queue` needs no setup. Rollback: an older orch ignores `<data>/activity.json`.

Follow-up in this repo (tasks.md "Workflow follow-up"): the `close-candidates` step closes `beads-orch-6fmj` and `beads-orch-clsm`; `beads-orch-95aq`, `beads-orch-esx` and `beads-orch-qdz1` stay open and build on this change; no `orch.toml` change for this repo. After the release and the restart of `orch run`, check that the next release logs the five sub-step lines and a heartbeat during its gate, that the phone gets the release notification, that `orch status` shows `Activity:` during a gate, and that `orch queue --all` lists the waiting tickets with their reasons.
