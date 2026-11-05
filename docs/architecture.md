# Architecture

For a high-level picture without implementation detail, read the [architecture overview](overview.md) first. Where the code is going, with its layers and migration rules, is in [Target architecture](architecture-target.md) (ADR-0119).

## Flow

```mermaid
flowchart LR
    plan["orch plan"] --> SP[system-plan]
    SP --> SA[system-arch] & SSA[system-security-arch]
    SP --> WP["work packages<br/>role:delegate repo:X"]
    WP -->|delegate| EP["epic + role:plan<br/>in repo X"]
    EP --> P[plan] --> I["impl-* / test"]
    I -->|gate green| R["review / security-review"]
    R -->|approved| RM[ready-to-merge] -->|orch approve records; loop merges| M["merge commit<br/>(merge_into)"]
    M -->|epic empty| WPD["work package closed"]
```

**One loop iteration** (`loop.run`; the pass is the scheduler of [The scheduler and the worker pool](#the-scheduler-and-the-worker-pool): steps 1–4 run in its thread, the merge pass, the approval summary, pipeline steps and step 5 run as jobs):
1. Reload the configuration when any layer changed (`C.reload_if_changed()` compares the `layers.fingerprint()` of `orch.toml`, the user and machine files, the team pin and each repo file's base-branch tip; one failing layer keeps the previous configuration of every layer, ADR-0086), then the machine-local schedule (`schedule.reload_if_changed()`, ADR-0045): `schedule.update(now)` picks the pass's active window and profile, stores it for `schedule.current()` and logs one `schedule: <window> (profile <p>) until <time>` line when the window or profile differs from the last pass (and at the first pass), plus one line when a hold starts or ends. The profile's `hold` joins the dispatch hold of `orch pause --all`: `tickets` holds `next_ticket` and the approval summary like the pause, `merges` skips `_merge_pending_ready` for the pass, `pipeline` skips `pipeline.tick`; no state is written. Gates and agent runs started in the pass read `schedule.current()` for `ORCH_GATE_WORKERS` and `nice`; running work keeps the profile it started with.
2. Close work packages whose repo epic has no open children.  After `check_changes`, `flow.prune` removes expedite marks whose ticket or change is finished.  After the merge pass, the gate-debt check (`loop._gate_debt`, see [Gate scopes and data files](#gate-scopes-and-data-files)) runs once, then the flaky-debt check (`flakydebt.check`, ADR-0113). After the merge retries and the review summaries, the ranking triggers and the [change pipeline](#change-pipeline) (one step per repo) run, unless orch is stopping.
3. Announce newly ready `human-task` tickets.
4. Take the first ready ticket (system DB first) whose role belongs to that DB's level and that carries no hold label.  A ticket that is not an epic and has an open descendant (an open issue whose id starts with `<id>.`) is skipped and logged once, so a replanned original waits for its sub-tickets. In a repo with `integration_branches = true`, those sub-tickets build on the integration branch of a mini change, and the original merges it into the base branch once (ADR-0105).  Among the rows that pass, orch picks by expedite rank, then stage (1 review, 2 rework, 3 in flight, 4 new), then `bd ready` position.  The WIP count is the open tickets that carry `awaiting-review` or `ready-to-merge` plus the running new work (`runs` entries with `"new": true`, written when a job starts a ticket of stage 4, expedited ones included); stage-4 rows start only while that count is below `[general] wip_limit` (a ranking ticket, role kind `rank`, is never held or counted: ADR-0111), and the free places are spent within one pass, so a pass starts at most `wip_limit` minus the count new tickets (logged once as `new work waits: <w> in review or merge, <n> new running, wip_limit <l>`; `0` switches the hold off; ADR-0110).  Databases are still walked in order, so the order holds per repo (ADR-0021). `next_ticket` and the read-only `orch queue` share `loop.dispatch_order`; the loop calls `progress.beat` from `collect` for due five-minute heartbeats.
5. Call the processor registered for the role's `kind`.
6. **No spinning on one ticket.** A *pass* is the run of dispatches between two idle moments (no job runs and `next_ticket` returns nothing). Before the processor runs, `loop.run` records the ticket's progress mark (status, labels and its entry in `state.json`, which holds the attempt counters). On the next read of the ready rows it compares the mark of the same ticket there (no extra `bd` call); a ticket that is no longer ready has moved on. A run that changed none of them (a handler that returned "retry" without acting) puts the ticket on the stalled list, logs `<id>: run changed nothing, skipped until idle` once, and removes it from the ready rows handed to `next_ticket` while other jobs may still run. The list is cleared only when the scheduler is idle (no job runs and nothing can start), so the next pass (the next poll, or the next `orch run --once`) picks the ticket again. A ticket that advances (a label, the status or a counted attempt changes) is picked again within the pass as before. Rows whose id starts with `<id>.` of a ticket whose job runs or has not been judged yet are held back too, so a sub-ticket read with labels inherited from its parent is not dispatched before a fresh read.

### The scheduler and the worker pool

ADR-0046 splits `orch run` into one **scheduler** thread and a pool of at most `max_parallel` **worker** threads (`pool.Pool`), all in the one `orch run` process of the workspace. The scheduler does the short work of a pass (the reloads, the state load, pause expiry, holds, syncs, expedite pruning, gate debt, rank triggers, `read_ready`, `notify_human_tasks`); long work runs as a **job**:

| Job kind | What it runs | Keys it owns |
|---|---|---|
| `merge` | the merge queue of one target branch of one repo, in merge-pass order: units of expedited trees first (the expedite rank of dispatch, `flow.expedite_rank`: mark position, then the rest), then the order of `bd list`; approved units captured at job start merge first (ADR-0030, ADR-0052), each group in expedite order | `target:<repo>:<branch>` and `ticket:<repo>:<id>` of every ticket in the queue. No other job merges: review, implementation without review, archive and spec sync (`gitops.merge_or_hold`) only apply the approval rule and mark the unit `ready-to-merge`; the next merge job merges it under the target key, with the approval, decided-tip checks and the `merging` marker of `orch status`. A change merge's job also holds the key of its integration branch. |
| `summary` | the approval summary (`_summarize_waiting`) | `summary` |
| `pipeline` | one step of one repo's change pipeline (`pipeline.tick_repo`) when that step is cheap (`pipeline.CHEAP_STEPS`: `close-candidates`, `propose`, `approve-proposal`, `plan`, `human:`); it takes no job slot | `pipeline:<repo>` |
| `pipeline-step` | the same tick for any other step (`command:`, `release`, `follow-up`, `restart-self`, plugin kinds); it counts against `max_parallel` like a merge | `pipeline:<repo>` |
| `ticket` | the processor of one ticket | `ticket:<repo>:<id>` |

- **Offer order.** In each pass the scheduler offers merge jobs (one per repo and target), then the summary, then pipeline jobs per repo, then ticket jobs in dispatch order (`next_ticket`, repeated while slots are free, skipping tickets whose key is owned). Holds (`orch pause --all`, a profile's `hold`) and `wip_limit` apply at each start. Before a pipeline `command:` step the scheduler starts no summary or ticket job (`pipeline.agent_start`), the step runs only once no such job runs, and no agent job starts until the step ended without an installation change, `restart-self` ran or the loop stopped (REQ-154 (i)). Each pass first drops an agent hold nobody will release (the pipeline is no longer at a `command:` step, or no pipeline job runs for a running step). When a dispatchable ticket is refused (agent hold of a pipeline, key owned by a job or wanted by a waiting job, no free slot), the loop writes the reason to `dispatch-refusal.json` in the data directory, which `orch status` ("Not starting:") and `orch queue --all` show, logs it once per change of reason, and after 10 passes with no job running logs a warning and sends a `message` notification. The scheduler then waits until a job ends, the poll interval passes or an interrupt arrives.
- **Keys.** Only the scheduler thread takes keys, in memory (`Pool.start` returns `None` when a key is owned or no slot is free), so no two jobs own one ticket, target or pipeline. A stale `bd ready` row of a running ticket is skipped; merges into one target run one after another, merges into different targets may run at once. A job can also claim keys from inside a job. Wanted keys hold back new jobs, so a release can claim both its release branch and the base for steps 3–5; it waits for merges that already own those keys.
- **State.** Each job loads its own state copy and saves through `save_state`, whose per-entry merge keeps the changes of other copies (`runs` is one of its per-entry sections). The scheduler reloads its copy each pass and after jobs end.
- **`runs`.** A ticket job writes its entry `runs["<pid>-<n>"]` (`kind`, `db`, `tid`, `pid`, `started`, `merging`) when it starts and removes it when it ends; while the job merges its approved ticket, the entry also has `step = "merge"` and `merging` names the ticket. A pipeline job writes `kind = "pipeline"` the same way for the length of its tick, so `orch status` lists it under Jobs; the pipeline entry's `ticked` (ISO time, the start of the last tick) is shown as `Last tick:` by `orch pipeline` (`last_tick` in `--json`). Merge and summary jobs are held only in the pool's memory. The single `running` marker of an older orch is read by recovery and `orch status`, never written.
- **Serial default.** With `max_parallel = 1` (no `machine.toml`, or a profile without the key) one job runs at a time and the scheduler waits for it before offering the next, so the order is the serial loop's: the merge pass, the summary, the pipeline step, one ticket, the next pass. While that one counted job runs, the scheduler still offers the cheap pipeline ticks once per poll interval (`serial_wait`), so a cleared pipeline wait advances at most one poll later even when a ticket or merge holds the only slot (beads-orch-r32a); a long pipeline step waits for the slot and logs `pipeline <repo>: tick skipped, no free job slot` once. A lower `max_parallel` after a profile switch stops new starts until enough jobs ended; nothing running is stopped.
- **Admission.** Inside a job, every agent run (`agents.run_agent`) and every gate of a stage (`gitops._gate_once` for attempt, rerun, merge, release and pipeline gates; not `probe_gate`) enters `pool.admit(need, label)` before its process starts: the count limits `max_gates` and `[tools.<name>] max_parallel`, then, when the profile sets `memory_reserve_mb` or a CPU setting that applies to that start (for a gate `gate_cpu_target` or `cpu_target`; for an agent run `cpu_target`) and another start runs, the memory, swap and CPU checks over `/proc/meminfo`, `os.getloadavg` and `os.cpu_count` against the start's estimate (`pool.Estimates`: the mean `peak_rss_mb` and cores of the last ten journal lines of its work, repo and tool, times 1.25). Gate estimates use the last ten samples with the same `gate_workers` and `nice` when at least one like gate exists; otherwise they use samples from any profile. The two CPU checks differ: the gate share (`gate_cpu_target`, for gates only) compares `cpus × share` with the running gates' estimates alone, plus the gate's own need (agents, load average and outside load do not count); `cpu_target` compares `max(load1, all running estimates)` plus the need with `cpus × target` for every start, gates included. A start alone always runs. A start whose own key has no estimate falls back to the same work with any tool (agent runs only), then to the same type (agent or gate) in the repo, and the waiting line names the source; only a repo without a measured line of the type keeps "waits until nothing else runs" (ADR-0110). A refused start waits inside its job, first in, first out, and logs `<label> waits: <reason>` once per reason; the waiting list goes to `<data>/pool.json` for `orch status`. A refused start parks its job and gives its slot back (at most `max_parallel` parked, none with `max_parallel = 1`), so another job may start. An admitted parked start waits for the next slot (`waiting for a job slot`), and no new job starts meanwhile; it does not keep the slot while it waits (ADR-0098). Outside `orch run` (`orch doctor --gate`) no admission is installed and starts run at once (ADR-0049).
- **Resource fields.** `util.sh(..., group=True)` registers each agent or gate process group until it is reaped, a sampler thread sums the RSS of each group from `/proc` every 2 s, and the leader is reaped with `os.wait4` on POSIX; the journal writes `peak_rss_mb` and `cpu_s` on the agent or gate line (null where unavailable, absent on reused gates).
- **Snapshot slots.** A reader run (planner, architect, reviewer, answerer, ranker, system roles) leases the lowest free slot `k` (`pool.lease_snapshot_slot`, at most `max_parallel` slots) for its duration and gets `<snapshot_root>/<repo>` for `k = 0` and `<snapshot_root>/.slot-<k>/<repo>` otherwise; the slot is reset in place when leased and never while leased, and the run's working directory and result file follow it. The scheduler's spec reads use slot 0 and are skipped for a pass while a job leases it. With `max_parallel = 1` only slot 0 exists, at today's path.
- **Locks.** Besides the state lock (`state.lock`, an `O_EXCL` file shared with `orch` commands), `orch run` holds in-process locks: one per database around every `bd` subprocess of `beads.py` (including `dep_add`), so orch starts at most one `bd` process per database at a time (agents' and the human's `bd` calls are separate processes); one per `(repo, branch)` in `merge_into` and `sync_integration` around reading the old commit and moving the ref; one in `hooks.emit` (plugins see one event at a time) and one in `util.log` (lines never interleave). **Order:** the state lock is outermost and never taken again inside itself; the `bd` and branch locks are innermost, held around one subprocess or one ref read and move, never while another lock is taken. The branch lock only orders orch's own threads; the compare-and-swap of `merge_into` still rejects a target moved by another process. `kinds.notify_deferred` claims a question's deferred notification under the state lock, and `cmd_ask` sets and clears it under the same lock, so a question is notified once.
- **Re-dispatch guard per ticket.** See step 6 above: the progress mark is taken per ticket job, and the stalled list is cleared only when the scheduler is idle.
- **Shutdown, recovery and failures.** See [Dispatcher lifecycle](#dispatcher-lifecycle). A pipeline restart (`restart-self`) waits until no job runs, and the scheduler starts nothing meanwhile.
- **Config reload mid-run (accepted risk).** `C.reload_if_changed()` runs in the scheduler and replaces the config's attributes one by one. A job that reads `C` (for example `C.roles`) during a reload may see the old value for one step and the new one for the next. Before ADR-0046 no reload happened during a run. The risk is accepted: reloads are rare, the new file is checked as a whole before anything is replaced, and a bad file keeps the old config. A machine-settings switch applies only to starts from the next pass on.

**Single-repo mode** (ADR-0014). A workspace is in single-repo mode when the repo named by `[workspace] system_repo` has `level = "repo"` (the default); there is no extra key. Otherwise it is in multi-repo mode, and the flow diagram above (`system-plan`, work packages, `delegate`) and the system roles (`system-plan`, `system-arch`, `system-security-arch`, `answer-system`, `system-spec-archive`, `delegate`) apply to multi-repo mode only.
- **Routing:** every level decision asks `config.is_system_level(db)`, never `db == C.system`. In single-repo mode `orch plan` and the plans for new security measures get `role:plan` instead of `role:system-plan`; a threat marked `"system": true` goes to the same repo with `role:security-arch`; a question with `--answerer system` or `opus` gets `role:answer-opus` and no mirror; a decision ticket gets `role:arch`. Delegation and the `reference = "system"` snapshot do not apply. The identity uses of the system repo stay: its DB comes first, its decisions are headed "System decisions", and the `$SYSTEM_*` / `$SYS_*` placeholders name it.
- **Validation:** a system repo with `level = "repo"` next to other repos is a `ConfigError`: `orch` exits 2 at start, and a reload logs `config reload failed` and keeps the previous configuration.
- **Legacy overrides:** repo-level overrides of the system roles (the former `orch init` workaround) keep working, and tickets already labelled with them still dispatch; the overrides can be removed.
- **Switching modes:** before a running workspace changes between single- and multi-repo mode, drain open questions and delegated work packages, or restart orch.

### The flow as data

orch describes its built-in flow as data (`flowdef.py`) and `orch flow show` prints it; the format is the [orch-flow graph](reference/flow-graph.md). The three diagrams below are generated by `orch flow show --level <level> --format mermaid` for a repo with default `[general]` values, and a unit test (`tests/unit/test_flow_docs.py`) fails when they differ from the renderer output. The multi-repo diagram above stays hand-written: no level covers it. The prose reference for the ticket level is the table in [A ticket's life](#a-tickets-life). The guide pages in [How orch works](guide/how/dispatch.md) have a unit test too (`tests/unit/test_mechanism_guide.py`): it fails when a page breaks the page shape, a built-in feature has no page or a page names none, a top-level command or a tuned catalog key is covered by no feature, or a role prompt is not named by a page.

The pipeline level (one repo) is shown for a repo whose `[repos.<db>.pipeline] steps` are `close-candidates`, `propose`, `approve-proposal`, `plan`, `release` and `restart-self`.

<!-- generated: flow pipeline -->
```mermaid
flowchart LR
  subgraph pipeline["pipeline"]
    pipeline_start(["finished change queued"])
    pipeline_1_close_candidates["close-candidates"]
    pipeline_hold_1[/"hold close-candidates"/]
    pipeline_2_propose["propose"]
    pipeline_hold_2[/"hold propose"/]
    pipeline_3_approve_proposal[/"approve-proposal"/]
    pipeline_hold_3[/"hold approve-proposal"/]
    pipeline_4_plan["plan"]
    pipeline_hold_4[/"hold plan"/]
    pipeline_5_release["release"]
    pipeline_hold_5[/"hold release"/]
    pipeline_6_restart_self["restart-self"]
    pipeline_hold_6[/"hold restart-self"/]
    pipeline_done(["done"])
    pipeline_start -->|"start"| pipeline_1_close_candidates
    pipeline_1_close_candidates -->|"done"| pipeline_2_propose
    pipeline_1_close_candidates -->|"fail"| pipeline_hold_1
    pipeline_hold_1 -->|"resume"| pipeline_1_close_candidates
    pipeline_hold_1 -->|"skip"| pipeline_2_propose
    pipeline_2_propose -->|"done"| pipeline_3_approve_proposal
    pipeline_2_propose -->|"fail"| pipeline_hold_2
    pipeline_hold_2 -->|"resume"| pipeline_2_propose
    pipeline_hold_2 -->|"skip"| pipeline_3_approve_proposal
    pipeline_3_approve_proposal -->|"done"| pipeline_4_plan
    pipeline_3_approve_proposal -->|"fail"| pipeline_hold_3
    pipeline_hold_3 -->|"resume"| pipeline_3_approve_proposal
    pipeline_hold_3 -->|"skip"| pipeline_4_plan
    pipeline_4_plan -->|"done"| pipeline_5_release
    pipeline_4_plan -->|"fail"| pipeline_hold_4
    pipeline_hold_4 -->|"resume"| pipeline_4_plan
    pipeline_hold_4 -->|"skip"| pipeline_5_release
    pipeline_5_release -->|"done"| pipeline_6_restart_self
    pipeline_5_release -->|"fail"| pipeline_hold_5
    pipeline_hold_5 -->|"resume"| pipeline_5_release
    pipeline_hold_5 -->|"skip"| pipeline_6_restart_self
    pipeline_6_restart_self -->|"done"| pipeline_done
    pipeline_6_restart_self -->|"fail"| pipeline_hold_6
    pipeline_hold_6 -->|"resume"| pipeline_6_restart_self
    pipeline_hold_6 -->|"skip"| pipeline_done
  end
```
<!-- end generated: flow pipeline -->

The change level:

<!-- generated: flow change -->
```mermaid
flowchart LR
  subgraph change["change"]
    change_start(["start"])
    change_propose["propose"]
    change_approve_proposal[/"approve proposal"/]
    change_proposal_merge["proposal merge"]
    change_plan["plan"]
    change_decisions["decisions"]
    change_tickets["tickets"]
    change_replan["replan"]
    change_archive["archive"]
    change_change_merge["change merge"]
    change_done(["done"])
    change_start -->|"start"| change_propose
    change_propose -->|"approval configured"| change_approve_proposal
    change_propose -->|"no approval step"| change_proposal_merge
    change_approve_proposal -->|"approved"| change_proposal_merge
    change_proposal_merge -->|"into base"| change_plan
    change_plan -->|"decisions created"| change_decisions
    change_plan -->|"no decisions"| change_tickets
    change_decisions -->|"done"| change_tickets
    change_tickets -. "replan" .-> change_replan
    change_replan -->|"replanned"| change_tickets
    change_tickets -->|"done"| change_archive
    change_archive -->|"integration branch"| change_change_merge
    change_archive -->|"no integration branch"| change_done
    change_change_merge -->|"into integration branch"| change_done
  end
```
<!-- end generated: flow change -->

The ticket level:

<!-- generated: flow ticket -->
```mermaid
flowchart LR
  subgraph ticket["ticket"]
    ticket_start(["start"])
    ticket_dispatch["dispatch"]
    ticket_implement["implement"]
    ticket_post_run_checks["post-run checks"]
    ticket_attempt_gate{"attempt gate"}
    ticket_replan["replan"]
    ticket_review["review"]
    ticket_approval{"approval"}
    ticket_human_approval[/"human approval"/]
    ticket_merge["merge"]
    ticket_needs_human[/"needs human"/]
    ticket_merged(["merged"])
    ticket_closed(["closed"])
    ticket_start -->|"ready"| ticket_dispatch
    ticket_dispatch -->|"dispatched"| ticket_implement
    ticket_implement -->|"done"| ticket_post_run_checks
    ticket_post_run_checks -->|"checked"| ticket_attempt_gate
    ticket_post_run_checks -. "base conflict" .-> ticket_implement
    ticket_attempt_gate -. "red" .-> ticket_implement
    ticket_attempt_gate -. "attempts used up" .-> ticket_replan
    ticket_attempt_gate -->|"replans used up or env failure"| ticket_needs_human
    ticket_replan -->|"sub-tickets carry the work"| ticket_closed
    ticket_attempt_gate -->|"green"| ticket_review
    ticket_attempt_gate -->|"no review_role"| ticket_approval
    ticket_review -. "changes_requested" .-> ticket_implement
    ticket_review -. "base conflict" .-> ticket_implement
    ticket_review -->|"rounds used up"| ticket_needs_human
    ticket_review -->|"approved"| ticket_approval
    ticket_approval -->|"no human needed"| ticket_merge
    ticket_approval -->|"human needed"| ticket_human_approval
    ticket_human_approval -->|"orch approve"| ticket_merge
    ticket_merge -. "send-back" .-> ticket_implement
    ticket_merge -->|"send-backs used up"| ticket_needs_human
    ticket_merge -->|"into base"| ticket_merged
    ticket_merge -->|"into integration branch"| ticket_merged
    ticket_needs_human -->|"label removed"| ticket_dispatch
    ticket_needs_human -->|"closed"| ticket_closed
  end
```
<!-- end generated: flow ticket -->

## A ticket's life

The rule: **orch's deterministic Python runs every gate, decides pass or fail, commits and merges.** Agents (models) write code, tests and review verdicts. They run tests only because their prompts say so, and orch never relies on those runs: it re-runs the gate itself and reads only its exit status. The table follows one implementation ticket (kind `work`) from dispatch to merge; the [generated ticket diagram](#the-flow-as-data) shows the same path as a graph.

| Step | Who | What | Tests |
|---|---|---|---|
| 1. Dispatch | orch (Python): `loop.run`, `kinds.process_work`, `gitops.ticket_worktree` | Picks the ticket, creates or reuses its worktree (for a ticket of an integration change it first creates the change's integration branch and merges the base branch into it; a held change leaves the ticket open without an attempt, see [Integration branches and the change merge](#integration-branches-and-the-change-merge)), sets it `in_progress` and merges the ticket's base (`ticket_base`: the integration branch for a ticket of an integration change, else the base branch) into a clean feature branch. A conflicting merge is left in progress for the agent (conflict markers, unmerged paths, `MERGE_HEAD`), and a finding at the top of the ticket's findings names the paths and tells the agent to resolve and `git add` them, and neither to commit nor to abort; orch concludes the merge (ADR-0018). A dirty worktree from an earlier attempt skips the merge; the base check of step 3 catches it. `kinds.pick_tool` chooses the tool from the role's `tools` (for a review role with `cross_family = true`, see [Role catalog and cross-family reviews](#role-catalog-and-cross-family-reviews)); a different tool than the ticket's last one is a switch: a fresh run in the same worktree, logged `<tid>: switching <old> → <new>`, no attempt counted | none |
| 2. Implement | agent (model): the role's `worker.md` or `tester.md` | Writes code and tests, answers with `.orch-result.json` ([Agent contract](#agent-contract)). A run that ended too early or left an unreadable result is continued once before the attempt counts ([Agent failures](#agent-failures-classify_agent)) | The prompt tells it to run the ticket's `TEST:` line and fix failures; the repo's `AGENTS.md` (must-do 2) asks for the full gate when run interactively. orch ignores these runs |
| 3. Post-run checks and attempt gate | orch (Python): `kinds.process_work`, `gitops.unresolved_merge`, `gitops.commit_all`, `gitops.ensure_base`, `gitops.run_gate` | After a `done` result, in this order: (a) **unresolved merge**: unmerged index entries (`git ls-files -u`), or, while a base merge is involved, a `leftover conflict marker` line of `git diff --check HEAD`, fail the attempt as `base merge not resolved: <paths>` (no commit, no gate); (b) **commit**: `commit_all` commits with the project's commit conventions and concludes a resolved merge (it also commits when only `MERGE_HEAD` exists); (c) **no change after send-back**: tree and base equal to those recorded at the last send-back fail the attempt as `no change after send-back` (no gate, no reuse; see [Send-backs](#send-backs-and-the-four-bounds)), unless every failing test named by the send-back lies outside the ticket's declared `Files:` scope (no declared scope: not held) and the finding's gate command also fails on the target's tip (`gitops.target_red`): then no attempt counts and the ticket waits (dispatch reason `target-red`) until the target moves; (d) **base check**: `ensure_base` merges the base when the branch does not contain it, and a conflict is a send-back (no attempt counted, no gate); (e) **gate**: runs the gate in the worktree through the gate shell, `gate_setup` first, then `attempt_check_command` (when set) before the selected attempt command. So the gate always runs on committed code that contains the current base | `attempt_check_command` (when set) + `TEST:` line, else `attempt_test_command`, else `test_command` (scope `attempt`); skipped when the tree and composed command already passed; one rerun with `gate_rerun` (without the check). A `code` failure counts an attempt and reopens the ticket; an `env` failure adds `needs-human`. See [Attempt gate and merge gate](#attempt-gate-and-merge-gate), [Gate reuse](#gate-reuse), [Gate rerun and flaky tests](#gate-rerun-and-flaky-tests) and [Failure classification](#failure-classification) |
| 4. Review ticket | orch (Python): `kinds.process_work` | Creates the review ticket (`review_role`; `security_review_role` for `security-sensitive` tickets) below the reviewed ticket (see [Ticket tree](#ticket-tree)). Without a `review_role` it goes straight to step 6 | none |
| 5. Review | orch (Python): `kinds.process_review`, `gitops.ensure_base`; agent (model): `reviewer.md` or `security-review.md` | Before the run orch checks the base on the implementer's worktree: a branch that does not contain the base gets it merged, and the reviewer sees the merged branch; a conflict closes the review ticket (`Superseded: <base> conflicts with the branch`), removes `awaiting-review` and sends the implementer back without counting a review round, and no reviewer runs. Otherwise the agent reviews the diff and answers `approved` or `changes_requested`; orch appends the note `Reviewed with <tool> …` to the review ticket and, on approval, records the tool as `review_tool`. Afterwards orch resets the worktree (`git reset --hard`, `git clean -fd`): reviewers never change code | None required: the prompt hands the reviewer `$GATE_RESULT` (the outcome of step 3) and says not to rerun the full suite; single tests only as evidence for a finding. The prompt is the same in every round: it includes no findings, earlier attempts, round count or earlier verdict (ADR-0036). Later commits on a ticket branch are named by their reason or `Continue work on <id>`. |
| 6. Approval | orch (Python): `gitops.merge_or_hold`, `cli.cmd_approve` records, `loop._merge_pending_ready` merges | `approved`: `gitops.hold_for_approval` decides by `require_approval` (ADR-0024): `false` merges right away; `true` adds `ready-to-merge` and waits for the human's `orch approve`; `"policy"` lets `approval.evaluate` decide from rules and a risk score, so a clear merge goes ahead and a risky one waits like `true`. `orch approve` records approval bound to the branch tip, shows its first 12 characters (ADR-0047) and exits. On its next pass, `orch run` merges approved tickets and change epics; a commit after approval voids it. A ticket of an integration change merges into its integration branch right away, whatever `require_approval` says; the approval moves to the change merge. All paths call the same `do_merge` | none |
| 7. Merge | orch (Python): `gitops.do_merge`, `gitops.merge_into` | Checks for open sub-tickets; for a ticket of an integration change, brings the base into the integration branch (`sync_integration`). Makes the feature branch contain the current ticket base again (`ensure_base`: merges only when the base is not an ancestor; a conflict is a send-back), runs the merge gate, then builds the merge commit without a working copy (`merge_into`, see [Merging](#merging-without-a-working-copy); with the `Reviewed-by:` trailer of `review_tool`), closes the ticket (`Merged into <target>`) and removes the worktree. Failure kinds and their treatment: [Merge failures](#merge-failures-do_merge) | Merge gate: for a ticket merge into a change's integration branch `integration_test_command` (scope `integration`), else `test_command` (scope `full`); the `TEST:` line only when both are empty; skipped when the exact tree already passed with the same scope's fingerprint. It gets the changed paths (`ORCH_GATE_CHANGED`) and a report directory (`ORCH_GATE_REPORT`); see [Gate scopes and data files](#gate-scopes-and-data-files) |

Notes:

- **No tests, no review.** A role with `run_tests = false` skips step 3 (`$GATE_RESULT` then says no gate ran) and, when `review_role` is empty, step 5. Only the merge gate of step 7 runs.
- **Tester `defect`.** When the tester's tests expose a bug in production code it answers `defect`. orch commits the tests, creates a `Fix defect found by <ticket>` ticket for `impl-complex` below the tester ticket, which then waits for it as for any open sub-ticket (a fix created by the fallback of [Ticket tree](#ticket-tree) gets a dependency instead). The tests stay and the fix must make them pass; the tester ticket then continues with a "Complete tests after defect fix" commit.
- **`changes_requested`.** The findings go back to the implementer's ticket, which is reopened for another round of steps 2 to 5. After `max_review_rounds` the ticket escalates to the role's `escalate_to`, or to `needs-human` when there is none.
- **Send-back.** A base conflict in step 3 or 5, or a conflict or failed merge gate in step 7, sends the ticket back to its implementer for another round of steps 2 to 7. Send-backs are counted and bounded by `max_sendbacks`; see [Send-backs and the four bounds](#send-backs-and-the-four-bounds).
- **A replanned ticket's mini change (ADR-0105).** When a replan of a ticket outside any change ends with 2 or more open work or replan sub-tickets, none of them started, and the repo has `integration_branches = true`, `gitops.open_replan_change` writes the plan record `<db>:replan/<ticket>` (format `replan`, epic the replanned ticket, no change folder). The sub-tickets build on the integration branch `<prefix>/replan-<ticket>` and merge into it with `integration_test_command`, as the members of a change do. The replanned ticket is the record's epic, not a member: when its sub-tickets are closed it runs once more from the integration branch, and its one merge into the base branch carries the whole mini change with the full merge gate and the repo's approval rule (REQ-521 to REQ-523). After that merge orch deletes the integration branch and finishes the record; a record whose ticket was closed by hand is finished at the next pass and keeps its branch. The direct path stays, with the log line `<ticket>: sub-tickets merge into <base> one by one: <reason>`, for `no integration branches`, `one sub-ticket` and `<id> already started`. A ticket inside a change or bug batch keeps that change's rules. No pipeline run starts after a mini change.
- **A replan keeps the work.** Before the replanner runs, orch keeps the replanned ticket's branch tip (only if it has commits over its base) as `refs/orch/replanned/<ticket>/<n>`, a ref that is no branch or tag and is never pushed. The replanner prompt names it, and a work ticket below a replanned ancestor gets an `Earlier attempt` section with the ancestors' refs. If git cannot keep the tip (a ref write fails, the branch cannot be inspected), the replan does not start: the ticket gets `needs-human` and keeps its branch. The refs are pruned when the ticket merges and, in every loop pass, when the ticket and all its sub-tickets are closed (merged or not); a tree with open work, a ticket not found or unreadable ticket status keeps them. Only `refs/orch/replanned/` is touched. The refs and the mini change are independent: when the replanned ticket enters a mini change (ADR-0105), the kept refs stay the earlier attempt's record, the sub-tickets build on the integration branch `<prefix>/replan-<ticket>` and not on the ticket's old branch, which the replan resets, and the pruning rule above is unchanged, so the refs go when the ticket merges or the whole tree is closed.
- **No gate for other kinds.** `plan`, `replan`, `answer` and `delegate` tickets run no gate and no review; they create tickets or answers instead of code.
- **Dispatch loop.** `orch run` repeats this for every ready ticket; see [Dispatcher lifecycle](#dispatcher-lifecycle).
- **The ticket's base.** Every "base" in the steps above is `gitops.ticket_base(db, i, s)`: the start point of the worktree, the base merged in steps 1, 3 and 5, the base recorded at a send-back, the range of the commit subject, `$BASE` in the worker and reviewer prompts, and the merge target of step 7. It is the change's integration branch for a ticket of an integration change, and the repo's base branch otherwise. Plans are always made against the base branch.

### Merging without a working copy

orch never runs `git merge` in a checkout it does not own (ADR-0019). `gitops.merge_into(db, branch, target, *, allowed, trailers=()) -> (ok, kind, why)` merges `refs/heads/<branch>` into `refs/heads/<target>`; `do_merge` calls it after `ensure_base` and the merge gate, so the target is always an ancestor of the branch:

1. `old` and `head` are the commits of target and branch (a missing branch is `env`). If `old` is not an ancestor of `head`, the target moved: `conflict`, `target moved: ...`.
2. `git commit-tree <head>^{tree} -p <old> -p <head> -m "Merge branch '<branch>' into <target>"` builds the merge commit. With `trailers` (only `do_merge` passes them, from `review_trailers`), a second `-m` adds them after one blank line, one per line; a trailer with a control character or line break is dropped and logged `<branch>: dropped a malformed merge trailer`. Its tree is the branch's tree, and it has the same two parents as a `--no-ff` merge. Author and committer come from the repo's git config.
3. `_move_branch` moves the target to the new commit. It reads `git worktree list --porcelain`:
   - **No working copy has the target checked out:** `git update-ref refs/heads/<target> <new> <old>`, a compare-and-swap. If the ref is no longer `old`, the target moved.
   - **One working copy has it checked out** (usually the human's main checkout): with uncommitted tracked changes (`git status --porcelain --untracked-files=no`) nothing is written and the kind is `checkout`. When it is clean, `git merge --ff-only <new>` runs there; a failed fast-forward (for example an untracked file in the way) is `checkout`.
   - **More than one working copy has it checked out** (only possible with `git worktree add --force`): `checkout`.

There is no force update, no `reset` and no `update-ref` without the old value. `_move_branch`, the single mover, takes a required `allowed(branch) -> bool` predicate (`merge_into` passes its own on): `movable` for the base branch and an integration branch that orch created and recorded, `release_movable` for a release merge, the integration record for `sync_integration`, or exactly the release branch of one release. Any other target is refused with kind `refused`, before anything is read or written. The release steps never run `update-ref` themselves: the release worktree has a detached HEAD, the release commit and the merge back are built and checked there, and only a validated tip is published by `_move_branch` under the branch lock; a rejected result leaves the branch where it was. Branch names come only from orch's own naming, never from agent output.

**Merging the base into a branch.** Every merge of a base ref into a checkout orch owns goes through `gitops.merge_base_into(path, ref, *, msg, no_commit, keep_conflict)`: `sync_with_base` (dispatch), `ensure_base` (post-run, review and merge base check), `sync_integration` (integration branches), the release merge-back in the pipeline and the `auto_merge` review preview. It runs git with `-c core.hooksPath=/dev/null -c rerere.enabled=false`, so no repository hook code runs in orch's merges and no recorded rerere resolution is replayed. Outcomes: `dirty` (tracked files have staged or unstaged changes: nothing is merged and nothing is touched; untracked gate artifacts do not count), `merged`, `conflict` (the unmerged paths are read and the merge is aborted when `MERGE_HEAD` exists; the preview and the dispatch conflict hand-off keep it). `sync_with_base` treats `dirty` as a skip (it returns true), `ensure_base` reports it as a `conflict` on the dirty paths, which sends the branch back.

**Target moved.** A failed compare-and-swap is not retried inside `merge_into`. `do_merge` goes back to its `ensure_base` step once: it merges the new target into the branch and gates again (gate reuse skips the gate only for an unchanged tree). If the target moves again, the merge waits with kind `moved`. A real conflict in that second base check is the usual `conflict` send-back.

**What the main checkout means now.** A main checkout on another branch no longer holds merges, and merges no longer change files under it. It matters only when it has the merge target checked out: then it is fast-forwarded when clean, and holds the merge (`checkout`) when it has tracked changes.

**Accepted race.** If the human checks out the target between `git worktree list` and `git update-ref`, the ref moves under that new checkout, and the merge's changes appear reverted in its index. The window is a few milliseconds. orch does not lock the human's checkouts, and the state is recoverable with `git reset --keep`.

### Integration branches and the change merge

With the per-repo key `integration_branches = true` (default `false`, see [extending](extending.md#integration-branches-reposdb-integration_branches)), the tickets of a change planned from a spec folder build up on one branch, and the change reaches the base branch in one merge (ADR-0019).

- **Which changes.** `specs.record_plan` sets `rec["integration"] = True` only for a record it creates while the key is on (a finished folder planned again counts as new). A change already running when the key is turned on stays on the base branch; a change on an integration branch stays there when the key is turned off, because orch reads the record, not the key.
- **Members.** `gitops.change_of(db, tid, s)` finds the open integration record a ticket belongs to: a recorded ticket, or any descendant of the change's epic (the archive ticket, replan sub-tickets, late children). The epic itself is not a member; its merge target is the base branch.
- **Name and creation.** The branch is `<feature prefix>/<folder name>` (`integration_branch(k)`, prefix from `[general] branch_prefixes`, default `feature`). `ensure_integration` creates it with `git branch` from the base branch before the change's first worktree; orch never checks it out in the main checkout. A name that fails `git check-ref-format --branch` or starts with `-`, or a branch of that name that orch did not create, sets `rec["blocked"]` and `needs-human` on the epic. When the human removes `needs-human`, `check_changes` checks the name again; if it is still unusable the change falls back to the base branch (`<k>: no integration branch; the change uses <base>`).
- **Following the base.** `sync_integration` merges the base branch into the integration branch in a temporary detached worktree under the repo's worktree directory (`_change-<name>`), and publishes the result with `_move_branch`. It runs before each new ticket worktree of the change, before each ticket merge into the integration branch and before the change merge. A conflict leaves the integration branch unchanged, records the paths in `rec["conflict"]` and puts `needs-human` on the epic (`Merging <base> into <name> conflicts in: <paths>. Merge it into <name> by hand; orch continues when <name> contains <base>.`). A moved or dirty integration branch is retried on the next pass.
- **Resolving a conflict (ADR-0038).** With `[repos.<db>] integration_conflict_role` set (default `""`, the hand merge above), `sync_integration` does not put `needs-human` on the epic. It creates one resolution ticket below the epic (`Merge <base> into <name>`, label `role:<role>` and the epic's `change:` label, a description of orch's text only) and stores its id in `rec["conflict_ticket"]` (`<k>: base conflict in <paths> → <tid> (<role>)`). If `bd_create` fails, the hand-merge text applies. The ticket is a normal member of the change, so the change merge waits for it (`specs._late_children`). `process_work` merges the current base into the ticket branch (which starts from the integration branch) and leaves the conflict in progress for the agent, as for ADR-0018. The merge source is `base_of(db)` (`gitops.resolution_of` finds the ticket), `$BASE` stays the integration branch, and orch concludes the merge with the subject `Merge branch '<base>' into <name>`. Bounds are `[general]` `max_attempts`, `max_sendbacks` and `max_review_rounds` with the role's `escalate_to`; they end in `needs-human` on the resolution ticket, not on the epic. A semantic conflict is a question (`orch ask`).
- **Reviewing a resolution.** The review is required (the role needs a `review_role`). `kinds.merge_resolution_section` adds a `## Merge resolution` section to the review prompt: `gitops.auto_merge` builds git's automatic merge of the integration branch and the newest base commit the branch contains, in a detached orch-owned worktree (`_automerge-<name>`), and the reviewer sees `git diff <tree> HEAD` with the paths listed as `Conflicted:` and `Beyond the conflict:`. The section depends only on refs and commits, so it is equal in every round (ADR-0036). `auto_merge` moves no ref.
- **Reaching the integration branch.** Only the resolution ticket, its review and a question ticket that blocks the resolution ticket (an open `orch ask --blocks <resolution ticket>`, so an agent answerer can run) pass the hold (`held_change`); other members and questions blocking other members stay held. The resolution enters the integration branch only by the normal member merge (`ensure_base`, integration-scope gate, `merge_into`). `check_changes` then clears the hold. It ends the episode otherwise too: a hand merge closes the open ticket (`Not needed: <name> contains <base> (merged by hand)`) and its review and removes its worktree and branch. A bd failure while ending an episode keeps the state and is retried on the next pass. A ticket closed without a merge, with the conflict still there, sets `conflict_ticket` to `""` and puts the hand-merge `needs-human` on the epic once, with the ticket named. A closed ticket with `Merged into <name>` drops the conflict and retries the newer base only when the base head moved since the resolution ticket recorded its head in its description; otherwise `conflict_ticket` becomes `""` and the epic gets the same one-time hand-merge `needs-human` escalation (the base is still not contained, and a retry would loop). There is at most one ticket per episode. While the ticket is open, `orch approve <epic>` and the change merge wait (`change` kind).
- **The hold.** While a change has `conflict` or `blocked`, `loop.next_ticket` skips its member tickets (logged `<tid>: held by change <k>` once) and their merges wait with kind `change`. `check_changes`, once per loop pass after `specs.sync_specs`, clears a conflict as soon as the base is an ancestor of the integration branch (`<k>: base conflict resolved`).
- **Ticket merges.** A member ticket merges into the integration branch after the full merge gate, without approval. `loop` merges such `ready-to-merge` members also in repos with `require_approval = true`.
- **The change merge.** When the archive ticket is closed (OpenSpec) or every recorded ticket is closed (Spec Kit), and no late child is open, `specs.sync_specs` sets `rec["change_merge"] = "pending"` and hands the epic to `merge_or_hold`. With `require_approval = true` the epic gets `ready-to-merge` and the notification `<epic> (<db>): change <name> ready → orch approve <epic>`; with `false` it merges at once. Under `"policy"` the unit is the change: `approval.Unit` of kind `change` with the integration branch as `branch`, labels and counters summed over the epic and all its tickets, and the diff taken from `base...integration branch`. A clear decision merges at once, a human decision holds the epic as with `true` and gets a summary run. `do_merge` for the epic checks for open descendants, runs `sync_integration`, runs the full merge gate in a temporary detached worktree of the integration branch, and merges it into the base branch with `merge_into`. After the merge, `_test_budget` stores measurements, looks up and notes paid own test-debt candidates, records an exceeded-budget note, then annotates an existing other candidate or files one. Then it sets `change_merge = "merged"`, deletes the integration branch (`git branch -D`), closes the epic with `Change merged into <base>`, sets `done`, logs `<epic>: change <name> merged into <db>/<base>` and emits `merged` with the epic as `ticket` and the integration branch as `branch`. A record with `integration` but no branch (no ticket ever needed a worktree) finishes as without integration branches.
- **The epic as merge unit.** With integration branches the epic closes after the change merge, not when the archive ticket closes (amending ADR-0012 Decision 4). A failed change merge gate does not send anything back: every ticket was gated on the integration branch already, so the epic keeps `ready-to-merge` and gets `needs-human` with the gate's finding.
- **Approval modes (ADR-0024).** `hold_for_approval(db, i, s)` is the single place that holds a merge into the base branch. `true` adds `ready-to-merge`, notifies and logs `ready to merge, waiting for approval`. `false` returns at once. `"policy"` calls `approval.evaluate`, stores the decision in the ticket's `approval` entry, and holds only when it says `human`; a new human decision also records `approval_summary` (`pending`, or `skipped` without a `summary` role) and notifies with the score, rules and summary lines; a skipped summary is retried at the loop step once a summary role exists or a tool is free (ADR-0024). A decision that fails to compute is stored as a human decision `inputs-unavailable:<reason>` (fail closed).
- **Status.** `orch status` prints a `Changes:` block with one line per open change that has an integration branch: open tickets, waiting for approval (`→ orch approve <epic>`), or held (base conflict, plus `; resolving in <tid>` while `conflict_ticket` names a ticket; blocked; needs human).

### How often the full suite runs

For an implementation ticket without findings the full suite runs at most twice, both times by orch:

1. the attempt gate (step 3), which runs the full suite only when no narrower `TEST:` line or `attempt_test_command` applies; `attempt_check_command` runs before every attempt command;
2. the merge gate (step 7) with `test_command`, which is skipped when the worktree tree and the command match a passed gate. With `integration_test_command`, a ticket merge into an integration branch runs that command instead, and the full suite runs once more at the change merge.

Agents do not run the full suite: an implementer or tester runs only its ticket's `TEST:` line, or no test suite when the ticket has none, and leaves the full suite to the gates above.

The agent's own runs in step 2 come on top of that, and reviewers run nothing in full. Every extra attempt or review round repeats step 3, and a merge after a changed base repeats step 7. What changes the count:

- `attempt_check_command` (per repo): a check run before every attempt gate command, after `gate_setup` in the same shell; its check and command are composed as `<check> && <command>`. It does not affect merge, release or rerun gates.
- `attempt_test_command` (per repo): a cheaper attempt gate, so the full suite runs at the merge gate only. It never narrows the merge gate.
- `integration_test_command` (per repo): a cheaper merge gate for ticket merges into a change's integration branch (scope `integration`). Ticket merges into the base branch, the change merge and the release keep `test_command` (scope `full`), so nothing reaches the base branch without the full suite.
- `reuse_gate_results` (per repo, default `true`): `false` always runs the gate, even for an unchanged tree.
- `gate_rerun` (per repo): reruns a failed gate once, with a command meant to rerun only what failed; empty means no rerun.
- `$GATE_RESULT`: spares the reviewer a third full run.

Details and rationale: [ADR-0011](adr/0011-gate-setup-and-gate-shell.md), [ADR-0013](adr/0013-gate-stages-reuse-and-rerun.md) and [ADR-0028](adr/0028-gate-scope-and-test-debt.md).

## Modules

| Module | Responsibility |
|---|---|
| `confkeys.py` | configuration key catalog, defaults and trust-class scope permissions (ADR-0086); imports only stdlib, `config` constants and `secrets`; does not load or merge layer files |
| `layers.py` | layered configuration (ADR-0086): reads the team, user, machine, workspace and repo layer files, merges them by one rule (tables add, leaves replace, `[layer] unset`/`lock`), checks every key against `confkeys`, records provenance with best-effort line locations for `orch config show` and `orch doctor` (`config-layers`), and fingerprints all layers for the reload; registers the features `team-config` and `repo-config`; the repo file is read with `git show <base>:<path>`, the team file from a pinned commit or package version, and no layer file runs code |
| `config.py` | find and load `orch.toml`, derived paths, repo helpers, prompt lookup (workspace override → bundled), the role catalog's selection (`DEFAULT_DESCRIPTIONS`, `role_description`, `propose_roles`, `catalog_roles`; ADR-0027) |
| `util.py` | logging, `clean_text` (the one terminal sanitiser, with an indent for continuation lines), stored UTC timestamps: `parse_time` (both forms), `utc_z`, `atomic_write` (temp file, fsync, atomic replace), `sh`, `git`, program resolution (`resolve`, and `program_path`, the executable-file test shared by `doctor.resolve_program` and the role catalog; it never runs a program), `replan_of` (the replanned ticket of a `replan/<ticket>` key, else `None`), per-run temp dirs (`make_run_temp`, `temp_env`, `remove_run_temp`, `run_temp`, `sweep_run_temps`, `temp_usage`; ADR-0042) |
| `secrets.py` | secret references (ADR-0035): `SECRET_KEYS`, `Ref`, `parse_ref`/`check_tables` for `orch.toml` (used by `config` at load), `resolve`/`source` (environment, then keyring, at use, never cached), `unresolved` for `orch run`'s start lines, `store`/`remove` for `orch secret`, `child_env_drop` for `util.sh` through the provider `config` binds; standard library only plus the lazy `keyring` import in `_keyring()`; imports no `beads_orch` module; used by `util`, `config`, `notify`, `doctor`, `loop` and `cli` |
| `failures.py` | the single failure classifier: `classify_gate` (env/code), `classify_agent` (protocol/quota/network/tool/unfinished/agent) and the `do_merge` failure `kind`; stdlib only, used by `gitops`, `agents`, `kinds` |
| `beads.py` | the only caller of `bd`; one database per repo via `BEADS_DIR`; `create_child` creates a child with only orch's labels and falls back when the parent is refused (ADR-0041); `write_gate_command` writes a ticket's gate command field with read-back and a `TEST:` line fallback, `metadata_support` probes `bd` once (ADR-0082); `set_priority` and `set_parent` write `bd update --priority` and `--parent` for bug triage and bug batches (ADR-0097); a pass cache serves repeated `bd show`, `bd list` and `bd ready` reads within one loop pass until orch writes to that database, and checks of a write read fresh; `gc` runs the scheduled `bd gc --skip-decay` with `store_bytes` and `backup_bytes` (size of `.beads`, the latter of `.beads/backup`); `set_counting` and `take_counts` count orch's own `bd` calls for the journal kinds `bd-gc` and `bd-calls` (ADR-0115) |
| `shared.py` | shared state in Beads (ADR-0081): `instance_id`/`known_instance_id` (orch's id `orch-<12 hex>` in `<data_dir>/instance`, passed as `BEADS_ACTOR` to orch's own `bd` calls only); the record format (`record_of`, JSON `v` 1 in the metadata key `orch`, at most 16 KiB, read back by `parse` field by field); `write` (one `bd update --set-metadata orch=<json>` per changed record after `save_state`, outside the state lock, never fatal, retried at the next save); `adopt` (merges a valid record into the local copy under the checks of the State table); `review_of` (the review → ticket mapping when the local one is missing); `migrate` (writes existing ticket records once per database at start, marks `beads_migrated`) |
| `state.py` | dispatcher state, questions (with system mirrors), pending decisions, memories, `state_lock()` |
| `journal.py` | run journal (ADR-0022): appends agent and gate lines to `<data_dir>/runs.jsonl` under the state lock, `append_bd_gc` and `append_bd_calls` write the `bd-gc` and `bd-calls` lines (ADR-0115), reads them back skipping malformed lines, `clean_usage`, `summarize` for `orch metrics`; gate scopes (ADR-0028): `SCOPES`, `gate_scope` (old lines read by stage), the bounded JUnit reader `junit_summary` (`REPORT_*` limits), `scope_rows` and `test_tables` for `orch metrics` and `--tests`, and `debt_window` for the gate-debt check; test budget (ADR-0034, amending ADR-0029): `budget_gates` and `test_budget` compute `est_s` from JUnit test counts and `noise_s` from earlier gate durations; `test_tables` adds both to the `budget` table; stdlib plus `config`, `util` and `state.state_lock`; used by `gitops`, `agents` and `cli` |
| `flakydebt.py` | flaky-debt check (ADR-0113): `group` (a test id without its trailing `[...]` part), `counts` (flaky rerun lines per test within the window and after the recorded time), `title`, `ticket_text` (fixed text, data only in an escaped JSON block), `check` (at most `MAX_PER_CHECK` = 3 tickets per repo, never raises) and the Feature `flaky-debt`; imports `journal`, `util`, `beads`, `config`, `hooks` and `notify`; used by `loop` |
| `approval.py` | merge approval (ADR-0024): `mode` (`true`/`false`/`"policy"`), the policy settings, `inputs` (labels, `git diff --numstat` of `base...branch`, review rounds, send-backs and flaky gates from state), the pure `decide` (rules `label`, `path`, `diff-size`, `adr-dir`, `security-dir`, `schemas-dir`, `orch-toml`, `loaded-file` and `inputs-unavailable` in `RULES` order, and the risk score; `loaded-file` from `Policy.loaded`, the `[plugins] files` entries and `prompts_dir` resolved from `C.home` and kept only inside the repo, ADR-0047), `evaluate`/`needs_human_approval` with the stored `approval` decision, `decision_text` and `clean` (a caller of `util.clean_text`); uses no agent output; stdlib plus `config`, `util`, `beads` and `state.tstate`; used by `gitops`, `agents`, `kinds`, `loop` and `cli` |
| `gatephases.py` | bounded phase-file reader, strict marker parser and orch-stamped journal phase list (ADR-0108, REQ-534, REQ-535); stdlib plus `journal` and `util` only |
| `gatebackends.py` | gate backends (ADR-0079): `Request`, `Result`, `Step`, `read_result` (bounded untrusted backend output), `LocalBackend`/`RemoteBackend`, the built-in `shell` backend, `run_local`, `run_stage` (the backends of a stage in order, rerun, remote polling and fallbacks) and the `gate-backends` feature |
| `containers.py` | the container engine (ADR-0083): the only module that starts engine or compose programs; `settings` (the `[containers]` table with defaults), `workspace_id`, `engine_call`/`compose_call` (argument lists, timeouts, the endpoint only in child processes), `variant` (`rootless-local`, `rootful-local`, `remote`; refuses the rest) and `EngineError`; imports `util`, `config`, `hooks` and `secrets`; the `container-engine` feature |
| `gitops.py` | worktrees (`worktree`, `ticket_worktree`), snapshot, base sync and base check (`sync_with_base`, `ensure_base`, `unresolved_merge`), commit conventions, acceptance gate with its rule choice by changed paths (`changed_paths`, `glob_match`, `choose_rules`, `compose`, ADR-0061), merge (`do_merge`, `merge_into`, `_move_branch`, `checkouts_of`, `movable`, `route_merge_failure`), integration branches (`ticket_base`, `change_of`, `change_epic`, `integration_branch`, `ensure_integration`, `sync_integration`, `resolution_of`, `auto_merge`, `check_changes`), send-backs (`send_back`), `needs_human`, the gate command accessor `gate_command` (ADR-0082: metadata key `test`, else the first `TEST:` line of the description), the `Candidates:` reader (`parse_candidates_line`, `_hand_written`, `change_candidates`, `change_candidate_ids`, ADR-0034) the test budget (`_test_budget`, `test_debt_text`, ADR-0029/0034) the integration branch of a mini change `<prefix>/replan-<ticket>` (`open_replan_change`, called after a completed replan; `integration_branch(k, rec)` reads the record's `branch_prefix`, ADR-0105) and the integration branch of a bug batch `<fix prefix>/bugs-<name>` (`change_of` finds its members through the plan record's `tickets` map, ADR-0097) |
| `budget.py` | deterministic UTF-8 token estimates, per-tool budgets and per-repo caps, marked cuts with balanced fences, total fitting and core-size refusal (ADR-0107); imports only stdlib and `config`, never `agents`, `kinds` or `cli` |
| `agents.py` | prompt rendering (with the role catalog `$ROLES`, `role_catalog`), ticket context, headless agent runs, result file; the in-process record of this process's agent-run intervals (ADR-0047: `run_agent` adds `[start, None]` under a lock before `_run_once` and sets the end in a `finally`, entries pruned 8 days after their end) and `ran_during(t)`, True for `None`, a time before the process start, within one second of a recorded run or after the start of a running one; never raises |
| `agent_env.py` | `agent_env()` returns the sh options (scrub dir, unset `BEADS_ACTOR`) shared by `run_agent` and the doctor live probe; imported by `agents` and `doctor` |
| `kinds.py` | built-in processors: `work`, `review`, `answer`, `plan`, `replan`, `delegate`; tool choice (`choose_tool`, `pick_tool`, with the cross-family preference `review_avoid_family`), the review note (`review_note`); re-exports `needs_human` from `gitops` |
| `hooks.py` | the kind registry, the strategy registry, the feature helpers (`features`, `has_key`, `builtin_features`, which returns the features of `BUILTIN_FEATURE_MODULES` without loading plugins; ADR-0065), which re-export the registry that lives in `feature_registry.py`, the channel registry (`channel`, `CHANNELS`; `ntfy` and `hook` built in, ADR-0067), events (including `gate_flaky`), plugin loading |
| `feature_registry.py` | the feature registry (`Feature`, `register_feature`, `FEATURES`, the `FEATURE_*_RE` patterns; ADR-0065, ADR-0095): a leaf module with no beads_orch import, so `secrets` can register a feature; `hooks` re-exports it |
| `skills.py` | agent skills (ADR-0091): the bundled `skills/<name>/SKILL.md` files, `front_matter`, `bundled`, `resolved` (workspace `skills_dir` overrides and additions, size and type checks, messages) and the atomic, symlink-safe `install` into `.claude/skills` and `.agents/skills` with `force` and `check`; stdlib only; used by `cli` and `doctor` |
| `strategies.py` | the agent strategies `generic`, `claude-code` and `codex`, `Failure`, `parse_reset`, `provider_of`, `family_of`, `effective_family`, `validate_strategies`; registry in `hooks.STRATEGIES` |
| `notify.py` | typed notification events (`NOTIFY_EVENTS` of `config`: group and title per event), `event`/`notify`, the `Notification` record, the built-in channels `ntfy` and `hook`, and `settings`, which builds an event's settings from the layers built-in default, `[notify.events.<group>]`, `[notify.events.<event>]`, then the active profile's group and event tables (`repeat_minutes` memory, console fallback when no channel sent); never raises; the `notifications` feature |
| `reviewreq.py` | review requests (ADR-0090): the `Provider` interface with `Ctx`, `Request` and `Approval`, `http_json` (the only network access, token in the `Authorization` header), the built-in providers `github` and `gitlab`, the per-pass sync of one pull or merge request per waiting unit, and the approval read-back that records an approval like `orch approve`; imports `config`, `secrets`, `hooks`, `approval` and `util`; used by `loop` and `doctor`; it never pushes, which `gitops.push_review_branch` alone does |
| `specs.py` | spec folders: `Spec:` lines, format detection, coverage, per-folder records (with `integration` for integration changes), delta plans, finishing folders, starting the change merge (`sync_specs` treats format `bugs` like Spec Kit: no archive ticket, one `_change_merge`; the folder readers skip it, ADR-0097); `has_no_folder` is true for formats `bugs` and `replan`, whose records have no change folder, and `sync_specs` leaves a `replan` record to its ticket's merge (ADR-0105); `change_group` maps journal tickets to their change through one `bd list --all` per repo (ADR-0039) |
| `candidates.py` | candidate ranking (ADR-0025): the ranking ticket (`request`, `open_ticket`, `due`), the two rank steps' inputs (`gather_rows`, `build_bug_input`, `build_final_input`, `input_text`), their trims (`trim_bugs`, `trim_final`, `RANK_STEP_MAX`), the candidate summaries (`summary`, `summary_cap`) and detail files (`write_details`, `clear_details`, ADR-0109), result validation and combination (`validate_bugs`, `validate_final`, `combine`), the bug-step reuse (`bug_step_digest`, `stored_bug_step`, `keep_bug_step`), the stored ranking and its diff (`entry`, `store`, `diff`), the shown order and numbers (`rows`), the Beads writes per autonomy level (`apply`); bug rows and their budget (`origin`, `is_bug_row`, `_bug_row`, `BUGS_MAX`, `BUG_SUMMARY_MAX`), the private writes `_remove_label` and `_create_bug_epic`, and the keys `bugs:<name>` and `tr:<n>` (ADR-0097); stdlib plus `config`, `util`, `beads`, `state`, `journal`, `approval.clean`, `flow` and `specs`; used by `kinds`, `loop` and `cli` |
| `decisions.py` | decision records (ADR-0074): `create` writes one Beads issue of type `decision` (priority 4, no parent, no `role:` label) and returns its id and the SHA-256 of the stored text, `entry_ok`/`load_map` check the registry map `decisions` of the state field by field, `register`, `registry`, `records`, `retire` and `state_of` (`ok`, `changed`, `missing`, `superseded by <id>`, `retired`); the only writer of that map; stdlib plus `beads`, `approval.clean` and `util`; `state.load_state` imports it lazily |
| `pipeline.py` | change and release pipelines (ADR-0026, ADR-0103): the descriptor `Kind` (`CHANGE`, `RELEASE`: state section, requests section, config tables, log prefix, hold title), the per-repo state entry (`entry`, `start`), the loop step `tick` (per repo one step of each kind per pass), the release triggers, the step `trigger-release`, requests from `orch pipeline`, holds through a pipeline ticket, the built-in step kinds (`close-candidates`, `release`, `command:`, `human:`, `restart-self`, `propose`, `approve-proposal`, `plan`), the confirmed close of a waited-on human task or hold ticket (`close_check`, ADR-0047), the next batch (`next_batch`), the bugs of a change batch in `propose` and `plan`, the no-op steps for a bug batch, the restart request; stdlib plus `config`, `util`, `beads`, `state`, `journal`, `approval.clean`, `flow`, `gitops`, `specs`, `candidates`, `pool`, `agents.install_fingerprint` and `agents.ran_during`, `notify.notify` and the `hooks` step registry; used by `loop` and `cli` |
| `openspec.py`, `speckit.py` | format adapters: task parsing, titles, the planner's input section (Spec Kit: also the constitution) |
| `archive.py` | the `openspec-archive` kind: archive a finished OpenSpec change with the CLI, without an agent |
| `doctor.py` | `orch doctor` (ADR-0023): the check registry (`Check`, `Result`, `Context`, `register`, `run`) with host, repo and tool scopes, the built-in checks (install, config, versions and logins, databases, programs, roles (`role-escalation`, `role-catalog`), `config-coverage`, `test-budget` (warns when the newest full merge gate shows no JUnit sign, ADR-0078), `bd-store` (warns when a store is over 1 GiB and the repo has no `bd_gc`, ADR-0115), roots, `temp` (ADR-0042), gate shell, `--gate`, `--live`, Windows `PATH`) and plugin checks; read-only, never writes to Beads, git or orch's state; stdlib plus `config`, `util`, `hooks`, `strategies`, `beads`, `journal`, `gitops.probe_gate` and `pipeline` (registers built-in features); used by `preflight` and `cli` |
| `preflight.py` | start-of-run checks run by `cmd_run`: the registered `doctor` checks `programs` and `gate-shell`, with preflight's own output and exit code 2; depends on `doctor`, `config`/`util` |
| `loop.py` | the main loop |
| `flow.py` | dispatch order (ADR-0021): `Candidate`, stages, `order`; pure functions over rows and state, stdlib plus `config`, no process; used by `loop`, `state` (`one_line`, for `q_display`), `beads` (`one_line`, for `create_child`'s log line) and `cli` |
| `slots.py` | work limits (ADR-0117, REQ-571): `Unit`, `units`, `count`, `waiting`, `limit` (the units of a repo that each end in their own merge: planned changes in `in_flight`, open bug batches holding a slot, open mini changes), `in_flight_of` (the `in_flight` validator) and `change_merge_priority` (re-exported by `gitops`); pure functions over the state, `bd` read only on request; stdlib plus `config`, `beads`, `flow` and `util`, never `gitops`, `pipeline` or `candidates` |
| `flowdef.py`, `flowrender.py` | the flow as data (ADR-0080): `flowdef` holds the ticket, change and pipeline levels as frozen dataclasses, `build(cfg, db, levels)` returns the `orch-flow` v1 document, `validate` checks it and `drift` compares it with the code; `flowrender` renders a document as text, Mermaid, DOT, JSON or BPMN 2.0 with a built-in layered layout; stdlib plus `config` and `flow`, no process; used by `cli` (`orch flow show`) |
| `graph.py` | `orch graph` (ADR-0085): classifies Beads rows of all repos as instances (`ticket`, `change`, `review`, `question`, `work-package`), links each to its flow step, builds the relations, loop counts, measured path and queue position, and returns the `orch-flow` v1 document with the instance layer filled; read-only; imports `config`, `flow`, `beads`, `shared`, `state`, `journal`, `loop` and `flowdef`; only `cli` imports it |
| `schedule.py` | office hours (ADR-0045) and host readings (ADR-0064): the one reader of the machine-local `machine.toml`, including `[host] name`; `settings_path` (location rules), `load` and its checks (`ScheduleError` `<file>: <key>: <problem>`), `Settings`/`Window`/`Profile`/`Active`, `host_info` (cached host id, CPU model and memory; name from current settings), `usable_cpus`, the pure `active(settings, now)` (first matching window, next switch within 8 days), `describe` (status and doctor text), the loop's per-pass state (`start`, `reload_if_changed`, `update`, `current`) and the clock `now`; stdlib plus `flow` (`one_line`), `util` (`log`) and `config` (`check_notify_table` for the profile `notify` tables); used by `loop`, `cli` (`orch status`), `notify` (`current()`, imported lazily), `doctor` (`machine-settings`), `gitops` and `agents` (`current()`, imported lazily) |
| `pool.py` | worker pool (ADR-0046): jobs and their keys (`Pool`, `Job`, `ticket_key`, `target_key`, `pipeline_key`, `SUMMARY_KEY`), claims (`claim`, `install_pool`, `uninstall_pool`), estimates from the journal (`estimate`, `Estimates`, `Estimates.lines()`), readings (`read_readings`), admission (`Admission`, `admit`, `install`, `Need`), parking of waiting jobs (`park`, `unpark`, `slot_for_parked`), the waiting list `<data>/pool.json` (`write_waiting`, `read_waiting`), snapshot slots (`lease_snapshot_slot`, `slot_root`, `slot0_leased`); stdlib plus `journal`, `util` and `schedule` (lazily); used by `loop`, `gitops`, `agents`, `specs`, and lazily by `cli` and `doctor`; `agentcli` does not import it itself |
| `progress.py` | phase registry and five-minute heartbeats (ADR-0057): `phase`, `beat`, journal-based `estimate`, atomic activity-file publication and `read_activity`; standard library plus `flow`, `journal`, `pool.Estimates` and `util`; used by `gitops`, `agents`, `pipeline`, `loop` and `cli` |
| `cli.py` | `orch` commands, including read-only `orch queue` (dispatch order and waiting reasons) and the `Activity:` block in `orch status` |
| `agentcli.py` | the `orch-agent` subcommands `ask`, `backlog`, `ids`, `result`; loads the run's config from `ORCH_AGENT_CONFIG`; delegates to `cli.cmd_ask`/`cmd_backlog` (ADR-0007); free text also from stdin (ADR-0008) |
| `core/` | target architecture (ADR-0119): `units` (`UnitKind`, `UnitRef`, the versioned `UnitRecord`) and `events` (the `Event` base with its idempotency key, the initial events, `EVENT_TYPES`); types only, standard library only, imports nothing outside `core` |
| `ports/` | target architecture (ADR-0119): `typing.Protocol` stubs `Tracker`, `Vcs`, `AgentRunner`, `GateRunner`, `Notifier`, `ReviewHost` and `SpecFormat` with their small value types; standard library and `core` only; nothing implements or uses them yet |
| `core/events.py` | the `Event` base with its idempotency key `<name>@<unit>#<version>`, the initial events, `EVENT_TYPES`, and the record form: `Event.to_record()` and `event_from_record()` give the JSON form stored in the outbox (the optional `row` carries the Beads row a hook needs) |
| `ports/outbox.py` | the Protocol `Outbox` (ADR-0122): `add` (False when the key is stored), `pending`, `mark` and `prune` |
| `services/events.py` | `SubscriberRegistry` and `EventBus` (`publish`, `drain`): stores each event before delivery, marks a subscriber before calling it (at most once), catches every subscriber error and logs `events: <subscriber> failed on <key>: <error>`; standard library only, logger and clock injected |
| `store/outbox.py` | `StateOutbox`: the `Outbox` port over the top-level `outbox` section of `state.json`, written through `state._rewrite_state` under the state lock |
| `app/events.py` | the composition root of the bus: one `EventBus` per process, the subscriber `plugin-hooks` (`hooks.plugin_hooks` maps `UnitMerged` to `merged` and a `UnitClosed` with outcome `unchanged` to `closed_unchanged`), `publish` and `drain`; `loop` drains once at start, after `load_plugins` |
| `services/`, `store/`, `app/` | target architecture (ADR-0119): further use cases of the merge service, admission manager, read model and flow engine (`services`), the unit repositories (`store`) and the rest of the composition root (`app`); their import rules are in [Target architecture](architecture-target.md#layers) and `tests/unit/test_import_boundaries.py` checks them |
| `adapters/` | target architecture (ADR-0119): empty package for the port implementations |

Dependency direction: `secrets` sits below `config`/`util`. It imports only the standard library, plus `keyring` lazily, and is imported by `util`, `config`, `notify`, `doctor`, `loop` and `cli`. `config` binds it to `C` once at import, so `util` never imports `config`. Above it: `config`/`util` ← `beads` ← `state` ← `journal` ← `approval` ← `gitops` ← `doctor` ← `preflight` ← `loop`/`cli`, and `gitops` ← `agents`, `gitops` ← `specs` ← `candidates` ← `kinds` ← `loop` ← `cli` ← `agentcli`. `doctor` imports `config`, `util`, `hooks`, `strategies`, `beads` and `gitops.probe_gate`, never `agents`, `kinds`, `loop` or `cli`; `preflight` imports `doctor` and `config`/`util`. `flow` sits beside `config`/`util` (it imports only `config`) and is used by `loop`, `state` (`one_line`, for `q_display`), `beads` (`one_line`, for `create_child`'s log line) and `cli`. `journal` imports only `config`, `util` and `state` (for `state_lock`), never `beads`, `gitops`, `agents`, `strategies` or `cli`, and is used by `gitops` (gate lines), `agents` (agent lines) and `cli` (`orch logs`, `orch metrics`). `hooks` and `notify` sit beside `state`. `candidates` (ADR-0025) sits between `specs` and `kinds`: it imports the standard library, `config`, `util`, `beads`, `state`, `journal`, `approval` (`clean`), `flow` and `specs`, never `gitops`, `agents`, `kinds`, `hooks`, `notify`, `loop` or `cli`, and is used by `kinds` (the `rank` processor), `loop` (the trigger step) and `cli`; `specs`, `gitops` and `approval` never import it. `pipeline` (ADR-0026) sits between `candidates` and `loop`: it imports the standard library, `config`, `util`, `beads`, `state`, `journal`, `approval` (`clean`), `flow`, `gitops`, `specs`, `candidates`, `pool`, `agents` (`install_fingerprint`, and `ran_during` for the close check of ADR-0047), `notify` (`notify`, for the one notification of an unconfirmed close) and `hooks` (the step registry), never `kinds`, `loop`, `cli` or `doctor`, and is used by `loop` (the tick and the restart) and `cli` (`orch pipeline`); nothing below it imports it, and the two places below it that must know about a run read plain state instead (`flow` the proposal ticket in `s["pipeline"]`, `approval.forced` the ticket field `human_approval`). `specs` sits between `gitops` and `kinds`: it imports `gitops` (`merge_or_hold` for the change merge) and `state`, is used by `kinds`, `archive`, `loop` and `cli`, and `gitops` never imports it (`specs → gitops`). `strategies` sits beside `hooks` and is used by `agents`, `kinds`, `loop` and `cli`. `schedule` (ADR-0045) sits beside `flow`: it imports only the standard library, `flow` and `util`, is imported by `loop`, `cli` and `doctor`, and lazily inside functions by `gitops` (`_gate_once`) and `agents` (`run_agent`) for `current()`; `agentcli` never imports it, which is why `cli`, `doctor`, `gitops` and `agents` import it inside functions only. `progress` (ADR-0057) sits above `pool`: it imports the standard library, `pool.Estimates`, `journal.duration_text`, `flow.one_line` and `util` (`log`, `pid_alive`), never any of its users; `gitops`, `agents`, `pipeline`, `loop` and `cli` use it. Its direction is `journal` ← `pool` ← `progress` ← `gitops`/`agents`/`pipeline`/`loop`/`cli`. `pool` (ADR-0046) sits beside `journal`: it imports the standard library, `journal` and `util`, and `schedule` only inside functions; it is imported by `gitops`, `agents`, `specs` and `loop`, and inside functions by `cli` and `doctor`. `agentcli` does not import it itself; it is loaded through `cli` → `gitops`, which is why it must never import `schedule` at module level. `failures` sits beside `config`/`util` (stdlib only) and is used by `gitops`, `agents` and `kinds`. `preflight` depends on `config`/`util` and is used by `cli` (`cmd_run`). `agentcli` is the top of the order: it imports `cli` and `config`, and nothing imports it (it is reached only through the generated `<data_dir>/bin/orch-agent` wrapper as `python -P -m beads_orch.agentcli`, with the running package's import directory pinned as `PYTHONPATH` for that process only and the cwd kept off `sys.path`; ADR-0007, ADR-0009, ADR-0010).

## State

| What | Where | Shared/Local |
|---|---|---|
| Tickets, labels, dependencies | each repo's Beads DB | Shared (Beads) |
| Per-ticket attempts, branch, findings, review mapping | `.orchestra/state.json` | Shared, moved: Beads `orch` record; `state.json` keeps a copy |
| Work packages, `wps` per ticket: the delegated work packages of a ticket | `.orchestra/state.json` | Shared, later; stays where it is |
| Decision registry, `decisions`: per database, record id → `sha`, `date`, `adr`, `areas`, `change`, `scope`, `source`, `superseded_by`, `retired` (`{date, reason}` or null); written only by `decisions.py`, read after a field-by-field check (`decisions.load_map`); older versions ignore it | `.orchestra/state.json` | Shared, later; stays where it is |
| Sequential id reservations, `ids`: `<db>:<prefix><n>` → `ticket` and `at`; held until the base branch contains an id at least as high | `.orchestra/state.json`; older versions ignore it | Shared, later; stays where it is |
| Reviewing tool, `review_tool` per ticket: the tool that ran the approving review; set on approval, removed when a new review ticket is created, on `changes_requested` and at a send-back; read only by `gitops.review_trailers`, which ignores a value that is not a configured tool | `.orchestra/state.json`; older versions ignore it | Shared, needs integrity first; stays in `state.json` |
| Per-ticket send-backs: the count (`sendbacks`, never reset) and the tree and base at the last one (`sent_back`, absent until a send-back) | `.orchestra/state.json` | Shared, moved: Beads `orch` record; `state.json` keeps a copy |
| Questions and answers; `notify_deferred` is `true` on a human question whose notification waits for the end of the run, because it may route the ticket to a replan (cleared when sent or routed); `asked_for` is the `--answerer` the agent gave, `triage_role` the answer role a human question was triaged to (ADR-0037), `reused_from` the id of the earlier question whose answer a repeat took over (it still counts toward the questions since the last replan), `stop` (`attempts` or `review-rounds`, written only by orch) marks a limit stop triaged before `needs-human` (ADR-0048) | `.orchestra/questions/<db>__<id>.json`; older versions ignore these fields | Shared, later; stays where it is |
| Questions already asked when the last replan finished, `questions_at_replan` (a malformed value counts as 0): from the `state.QUESTION_ROUTE_AT = 3`rd question since then, a ticket whose open questions all go to a human is routed to the replan role (while `max_replans` allows) instead of notifying | `.orchestra/state.json`; older versions ignore it | Shared, moved: Beads `orch` record; `state.json` keeps a copy |
| General answers not yet documented | `.orchestra/decisions/<db>.jsonl` | Shared, later; stays where it is |
| Planned spec folders (tasks, base commit, task → ticket) | `specs` in `.orchestra/state.json` | Shared, later; stays where it is |
| Change pipeline, `in_flight` (at most 20 entries with `name`, `key`, `change_ticket`, `plan`, `run`) `early` (marks a run started for a free slot) and `skipped_propose` (the last run skipped `propose` for a full set of slots) | `.orchestra/state.json`; older versions ignore these fields | Shared, later; stays where it is |
| Change ticket, `change_ticket` per spec folder record: the open epic every ticket of the folder's plan lives below; it is also the record's `epic` (ADR-0041). A record without it keeps its inferred epic | `specs` in `.orchestra/state.json`; older versions ignore it | Shared, later; stays where it is |
| Integration changes, per spec folder record: `integration` (planned with integration branches), `integration_branch` (the branch orch created), `conflict` (paths of a base conflict that holds the change), `conflict_ticket` (the resolution ticket of the conflict, `""` after a fallback to the human), `blocked` (why no branch could be created), `change_merge` (`pending`, then `merged`) | `specs` in `.orchestra/state.json`; older versions ignore these fields | Shared, later; stays where it is |
| Test budget, `test_budget` per change record: `gate_s`, `added_s`, `noise_s`, `est_s`, test increases, and gate ids/times, or `{}` when there is no reference gate or the measurement failed | `specs` in `.orchestra/state.json`; older versions ignore it | Shared, later; stays where it is |
| Expedite marks, `expedited`: a list in marking order (`db`, `kind` ticket or change, `id`, `since`); written by `orch expedite`/`orch unexpedite` and by the loop's prune | `.orchestra/state.json`; older versions ignore it | Shared, later; stays where it is |
| Approval decision, `approval` per ticket (or the change's epic): `v`, `human`, `score` (null when inputs failed), `threshold`, `rules`, `contributions`, `fingerprint` (branch tip and policy hash), `decided_at`, `error`. Read back only after a shape check; an automatic decision is always recomputed | `.orchestra/state.json`; older versions ignore it | Shared, needs integrity first; stays in `state.json` |
| Review summary, `approval_summary` per ticket: `status` (`pending`, `done`, `failed`, `skipped`), `tip`, `text` (cleaned, at most 4000 characters), `reason`, `tool`, `at` | `.orchestra/state.json`; older versions ignore it | Shared, needs integrity first; stays in `state.json` |
| Seen policy labels, `policy_labels_seen` per ticket: sorted configured approval labels orch read from Beads at a run snapshot or a decision; they count for every later decision of a unit containing the ticket, never shrink, read only after a shape check | `.orchestra/state.json`; older versions ignore it | Shared, needs integrity first; stays in `state.json` |
| Event outbox, `outbox` (ADR-0122): idempotency key → `{"event": {...}, "subscribers": [...], "delivered": [...]}`; written only by `store/outbox.py` through `state._rewrite_state`, each mark before its subscriber runs; the row of a fully delivered entry is dropped and the entry removed after 7 days; a bad stored entry is skipped (`events: skipped stored entry <key>: <why>`); older versions keep it as an unknown section | `.orchestra/state.json` | Shared, later; stays where it is |
| Flaky gate counter, `flaky_gates` per ticket: how often a gate passed only on rerun (counted by `gitops`, read by the risk score) | `.orchestra/state.json`; older versions ignore it | Shared, needs integrity first; stays in `state.json` |
| Running jobs, `runs` (ADR-0046; merged per entry on save): job id `<pid>-<n>` → `kind`, `db`, `tid`, `pid`, `started`, `merging`, and `step = "merge"` while a ticket job merges its ticket; written by ticket jobs at start, removed at the end, kept after an unexpected error for recovery; shown in the `Jobs` block of `orch status`. The single `running` marker of an older orch (`db`, `tid`, `pid`, `started`, `step`, `merging`) is read by recovery and `orch status`, never written | `.orchestra/state.json`; older versions ignore `runs` | Local |
| Waiting starts (ADR-0046): label, work, reason and estimates of each start that waits in admission, rewritten atomically when the list changes; read only by `orch status` | `<data>/pool.json`, not a state field | Local |
| Current activity (ADR-0057): phase subjects and text, depth, start time and expected duration; local file written only by `orch run`, read only by `orch status` while the pid is alive; not a state field | `<data>/activity.json` | Local |
| Provider pauses (class, end time, detail, network step; manual pauses also record who set them and when) | `s["paused"]` in `.orchestra/state.json` | Local |
| Agent logs | `.orchestra/logs/` | Local |
| Candidate ranking, `candidates` (a dict, merged per field on save): `v`, `at`, `db`, `ticket`, `batches`, `housekeeping`, `where` (candidate id → repo), `previous` (the ranking before, for the diff), `pins` (candidate ids set by `orch candidates pin`, dropped when used up; a legacy `pinned` list of batch names is converted), `applied` (keys of applied actions), `shown` (what `orch candidates` last showed, binds `accept` numbers), `open` (the open ranking ticket), `requested_at`, `done_seen` (finished changes already seen), `bug_step` (the last valid bug-step result with the digest of its input, `at` and `ticket`, for reuse; ADR-0109). Read field by field after a shape check; an entry of another `v` reads as empty | `.orchestra/state.json`; older versions ignore it | Shared, later; stays where it is |
| Release pipeline, `release_pipeline` (the same entry shape per repo as `pipeline`, plus `pending` (`by`, `at`) and `last` (`version`, `tag`, `run`, `at`); only the loop writes it), `release_requests` (keys `<db>:<time>:<hex>`, written by `orch release`, applied and removed by `tick`) and `release_triggers` (keys `<db>:<source>`; value `db`, `source`, `after`, `at`) (ADR-0103) | `.orchestra/state.json`; older versions ignore it | Shared, later; stays where it is |
| Change pipeline, `pipeline` (a dict per repo, merged per repo on save; only the loop writes it): `v`, `seen` (finished changes already seen), `queue` (finished changes waiting for a run), the run (`run`, `change`, `name`, `commit`, `started`, `steps` copied at start, `index`, `state` `running`/`waiting`/`held`/`done`, `since`, `message`, `ticket`), `hold` (`ticket`, `step`, `index`, `since`, `reason`), `close_check` (`null` or `{"ticket", "state"}` with `unconfirmed`/`confirmed`, ADR-0047; malformed or missing reads as `null`), `batch`, `change_ticket` (the batch's change ticket, reset with `batch` by a new run; ADR-0041), `proposal` (`ticket`, `change`, `folder`, `candidates`, `change_ticket`), `plan`, `version`, `tag`, `release` (release progress, including `back`, the merge-back commit id), `nothing_released` (bool, default false; true when release found no changelog fragment), `installed`, `restart` (`from_pid`, `at`), `paused`, `proposed` (the last 20 proposed changes with their candidates and `change_ticket`), `unreleased` (`ticket`, `name`, `run`; at most 50), `data` (plugin step data). Read field by field after a shape check; an entry of another `v` reads as empty, and a malformed run (`state`, `steps` or `index`) is held, not guessed | `.orchestra/state.json`; older versions ignore it | Shared, later; stays where it is |
| Pipeline requests, `pipeline_requests`: one entry per request of `orch pipeline start`/`pause`/`resume`/`skip`, under a new key `<db>:<time>:<random>` with `db`, `action`, `batch` or `step`, `at`; written only by the command line, applied and removed by the loop | `.orchestra/state.json`; older versions ignore it | Shared, later; stays where it is |
| Forced approval, `human_approval` per ticket: `"approve-proposal"` on a proposal ticket of the change pipeline; its merge waits for approval whatever `require_approval` says | `.orchestra/state.json`; older versions ignore it | Shared, needs integrity first; stays in `state.json` |
| Recorded approvals, `approvals`: approver and branch tip for each approved ticket or change epic; approval is valid only for that tip | `.orchestra/state.json`; older versions ignore it | Shared, needs integrity first; stays in `state.json` |
| Manual provider pauses, `paused` entries with class `manual`: provider, end, who set it and reason | `.orchestra/state.json`; older versions treat open-ended entries as expired | Local |
| Dispatch hold, `dispatch_pause`: end, who set it and reason for `orch pause --all`; holds new tickets and agent runs | `.orchestra/state.json`; older versions ignore it | Local |
| Run journal: one JSON line per agent run and per gate execution (`"v": 1`, `"type": "agent"` or `"gate"`), per merge gate run discarded because its target moved (`"type": "gate_discarded"`: ticket, repo, target, commit, reason, at), and per change pipeline step outcome (`"type": "pipeline"`: repo, run, change, step, outcome, the rendered command, exit code, times); ids, names, times, exit codes, classes, outcomes, the gate command, the rendered pipeline command, file paths and token counts only; gate lines also carry `scope` and, from a JUnit report, the bounded summary `tests` (ADR-0028). `gate_discarded` records let metrics consumers count discarded gate runs; `orch metrics` output is unchanged. Created with mode 0600, appended under the state lock; no rotation, so it grows. May be deleted or moved at any time, orch creates it again. `[general] journal = false` stops writing (ADR-0022) | `<data_dir>/runs.jsonl` | Local |
| Gate debt, `gate_debt`: per repo `ticket` (the gate-debt ticket orch filed) and `filed` (ISO 8601 UTC time); written and read only by `loop._gate_debt`, a malformed entry is logged and treated as absent (ADR-0028) | `.orchestra/state.json`; older versions ignore it | Shared, later; stays where it is |
| Flaky debt, `flaky_debt`: per repo and test group `ticket` (the fix ticket orch filed) and `filed` (ISO 8601 UTC time); written and read only by `flakydebt.check`, a malformed entry is logged and treated as absent (ADR-0113). Gate lines of the journal with stage `rerun` and `flaky` true carry `flaky_tests` (at most 10 test ids) | `.orchestra/state.json`; older versions ignore it | Shared, later; stays where it is |
| Per-workspace instance lock | `.orchestra/orch.lock` | Local |
| Other local keys: `index` (ticket → database), `notified`, and the ticket fields `session`, `last_gate`, `gate_ok`; also `state.lock`, `bin/` | `.orchestra/` and `<data>/` | Local |
| Other keys that need integrity before they move: the ticket fields `had_defect` and `decision` | `.orchestra/state.json` | Shared, needs integrity first; stays in `state.json` |
| Owner of an `in_progress` ticket: the assignee, set by `bd update <id> --claim` to orch's instance id and cleared when the ticket leaves `in_progress` | the ticket's Beads assignee | Shared (Beads) |
| Shared ticket record, the Beads metadata key `orch` (ADR-0081): JSON `v` 1 with `attempts`, `review_rounds`, `sendbacks`, `replans`, `history` (last 20), `findings`, `branch`, `sent_back`, `questions_at_replan` and, on a review ticket, `review_of` (its parent, the review → ticket mapping); written by `shared.write` after each save that changed a record, read back by `shared.adopt` under checks (counters never below the local copy, `branch` must name the ticket and pass the ref check, `review_of` must be the dotted parent) | the ticket's Beads metadata, `orch` | Shared (Beads) |
| Migration marker, `beads_migrated`: per database the ISO 8601 UTC time at which `shared.migrate` wrote the existing ticket records to Beads; unset until every write succeeded; older versions ignore it | `.orchestra/state.json` | Local |
| Instance id `orch-<12 hex>`: orch's assignee for the tickets it claims; created once, a new node gets a new id | `<data>/instance` | Local |

`.orchestra/orch.lock` is an **OS file lock** (`msvcrt.locking` on Windows, `fcntl.flock` on POSIX), held by `orch run` for the whole run and released by the OS on exit (crash or kill); it is never deleted, and a leftover file never blocks a start. The data directory must therefore be on a **local filesystem** — advisory file locks on network shares (NFS, SMB) are not reliable. See ADR-0006 Decision 5 (amended by OpenSpec `os-instance-lock`).

`state.json` can be rebuilt by hand from Beads in an emergency. Losing it loses no attempt counters and no review → ticket mapping: they come back from the Beads `orch` record when orch dispatches the ticket or processes its review (`shared.adopt`, ADR-0081). It loses only the local keys and the sections not yet moved (specs, candidates, pipeline, approvals), not the work.

## Candidate ranking

`orch candidates` ranks and batches the open OpenSpec candidates (ADR-0025; configuration in [extending.md](extending.md#candidate-ranking-candidates-rolesrank)). A candidate is a Beads issue with the label `openspec-candidate` that is not closed and has no `role:` label, so orch never dispatches it.

- **The ranking ticket.** `candidates.request` creates one ticket in the system repo's database with only the label `role:<[candidates] role>` (priority 0, the highest, so the pipeline's propose step never waits behind ordinary work; type `chore`, no branch, no parent, never labelled as a candidate). At most one is open per workspace, found by the id in the state entry `candidates.open` plus its Beads status, never by a label search. Its role has kind `rank`, so the WIP limit neither holds nor counts it (ADR-0111); it still takes its stage and priority in the order, and `orch expedite <id>` runs it first.
- **Input.** `kinds.process_rank` (kind `rank`, an agent kind) runs the role's read-only tool in the snapshot. The agent does not query `bd`. `candidates.gather_rows` reads all repos' rows once; from them orch builds the inputs of two steps (ADR-0109). Each input becomes `$RANK_INPUT`: one JSON document with control characters and backticks escaped, cleaned and cut per field.
- **Two steps.** One ranking ticket runs a **bug step** and a **final step** in one snapshot lease, with the tool chosen once. Each step is one `run_agent` call with its own prompt and result; orch removes the result file between them. A step without input starts no agent (no bug rows: no bug step; no open candidates: no final step).
  - The bug step (`ranker-bugs.md`, `candidates.build_bug_input`) gets an index of the open candidates (`id`, `db`, `title` cut at 80, `priority`, `detail`) and the bug rows of ADR-0097 (at most 80, the rest in `omitted_bugs`). Its input holds no time and no state. Its result is `fold`, `bug_batches`, `triage` and `overlaps`.
  - The final step (`ranker.md`, `candidates.build_final_input`) gets one **summary** per open candidate (at most 100, the rest in `omitted`), the candidates closed in the last 7 days (at most 30, reasons cut at 120), the expedite marks, the pins, the previous ranking and the changes (at most 30) with their run-journal totals. It sees no bug row; each summary's `bugs` lists the bugs the bug step folded into it. Its result is `batches` and `housekeeping`.
- **Budget.** Every rendered step prompt (template plus input, UTF-8 bytes) is at most `candidates.RANK_STEP_MAX` = 51 200 bytes, the default budget of a 128 000-token tool. orch renders the template with an empty input first; when that leaves under 4 096 bytes, the ticket gets `needs-human` (`rank <step> prompt is <N> bytes before any input, over the limit 51200: shorten prompts/<file>`) and no agent starts. Then it trims in a fixed order. `trim_bugs`: bug rows from the end into `omitted_bugs`, then index rows, then `omitted_bugs`. `trim_final`: `closed_recently` and `changes` from the oldest, then the summary cap (`summary_cap(room, n)` = `room // n` clamped to 200..600 bytes), below the floor the lowest-priority summaries into `omitted`, then `omitted` from the end. `expedited`, `pinned` and `previous` are never trimmed.
- **Summaries.** `candidates.summary` is deterministic, no model is involved: `id`, `db`, `title` (cut at 120), `priority`, `type`, `age_d`, `batch`, at most 10 `links` (id and type), at most 10 folded `bugs`, `text_chars` (length of the full description plus notes), `goal` (the description from its start, whitespace collapsed, filling the rest of the cap, ` [cut by orch]` when cut) and `detail`. When the fixed fields alone exceed the cap, `links` and then `bugs` shrink from the end; at the floor, empty `age_d`, `batch`, `links` and `bugs` keys may be absent, and `id` is never blanked (a cut of it is kept); a long id can leave `title` and `goal` blank. While summaries are dropped into `omitted`, the omitted rows keep at most 1/4 of the limit (`OMITTED_SHARE` = 4).
- **Detail files.** Before each step orch writes the full detail of each candidate (description and notes cut at 8 000 characters each, links as before) to `<snapshot root>/.orch-rank/c<n>.json`, named by position, never by ticket id, and removes the folder again after the step whatever its outcome (`write_details`, `clear_details`, in a `finally` block). Both prompts name the folder as `$RANK_DETAILS` and tell the agent to read a file only when the summary or title is not enough, as data. A write or removal failure gives `needs-human` `rank input unavailable: detail files`.
- **Reuse of the bug step.** After a valid bug step orch stores `candidates.bug_step` (`digest`, `at`, `ticket`, `result`), where `digest` is the SHA-256 of the trimmed bug-step input text. When the next ranking's bug input has the same digest, orch revalidates the stored result against the new input, logs `candidates: bug step unchanged, reused` and starts no agent for that step. A bug step without a valid entry keeps the stored entry.
- **Validation.** `candidates.validate_bugs` and `candidates.validate_final` are pure. The bug step's validation reads only `fold`, `bug_batches`, `triage` and `overlaps` (ADR-0097, ADR-0109); the final step's reads only `batches` and `housekeeping` and ignores `bugs`, `bug_batches`, `triage`, `overlaps` and a batch's `bugs` with one log line (`final step bug fields ignored: …`), so a custom `ranker.md` that still asks for them keeps working. They check names, sizes, types and every id against the step's input, apply the limits (100 batches, 100 proposals, 50 ids, reasons cut at 500 characters) and return the kept part plus one drop message per dropped item. A bug step without a valid entry counts as an empty bug part; the final step still runs. `candidates.combine` joins both parts into one `Ranking`: batches and housekeeping from the final step, each batch's `bugs` set to the folded bugs of its candidates (at most 10), and the bug lists from the bug step; a bug batch whose name a change batch uses is dropped. No valid batch and no valid bug batch or triage verdict fails the run: the previous ranking stays and the ticket gets `needs-human`. An `env` or `tool` failure in either step ends the ticket as before.
- **Journal.** Each step writes its own agent line; rank lines carry `step` (`bugs` or `final`) and `prompt_bytes` (the UTF-8 length of the prompt sent). A reused bug step writes no line.
- **Storage.** `candidates.store` keeps the ranking in orch's state (`candidates`, see [State](#state)), not in Beads, with the previous one for the log diff (`batch <name> moved up 3 → 1`, `new at`, `gone`). The pins and the shown order live in the same entry and are merged per field on save.
- **Human order.** `candidates.rows` gives the shown order and the numbers: batches with expedited candidates first, then pinned batches in pin order, then the agent's order, then the housekeeping proposals. Expedited roots (marks on tickets and changes) are listed above and are fixed; the agent cannot change them. A pinned name missing from a new ranking stays and is reported.
- **Writes per level.** `[candidates] autonomy` 0 writes nothing to any candidate. At 1 only `orch candidates accept` writes (`batch:<name>` labels and the `close`, `merge`, `split` and `link` proposals). At 2 every stored ranking also sets the batch labels, removes stale ones and adds the `link` proposals as `related` dependencies; `close`, `merge` and `split` still need `accept`. Every candidate is read again before a write, and every write goes through `beads.py`. All label writes and all creates in `candidates.py` go through two private functions that allow only `batch:<name>` labels and tickets labelled only `openspec-candidate`, so no write adds a `role:` label.
- **Triggers.** The loop step `_rank_triggers`, after `_summarize_waiting` and before the ready read, creates a ranking ticket when a change finished (`on_change_merged`, from the `done_seen` list) or the last ranking or request is older than `every_h`, and never while one is open. It also creates one when an expedite mark or a pin names an open candidate that no stored batch holds and that `candidates.asked` (the last 200 ids, written by orch) does not hold yet, with the trigger `expedited <id>, not in the ranking` or `pinned <id>, not in the ranking`; each id requests a ranking at most once, and only when the `[candidates] role` exists with kind `rank` (ADR-0111). The check runs in the loop, so a mark made while orch was stopped counts too. Its body is wrapped so an error is logged (`candidates: trigger failed: <type>`) and never stops the loop. `orch candidates rank` creates the same ticket on request.
- **Acting on the ranking (autonomy 3).** `[candidates] autonomy = 3` does what 2 does, and the change pipeline's `propose` step takes the top batch of the shown order by itself (see [Change pipeline](#change-pipeline)). It loads only when a repo's pipeline has a `propose` step; otherwise it is rejected at load, naming the change pipeline.

## Change pipeline

The change pipeline runs the steps that follow a finished change, per repo (ADR-0026; configuration and operation in [extending.md](extending.md#change-pipeline-reposdbpipeline)). It is a state machine in `pipeline.py`, not a set of tickets and not a hook: it has an order, waits across loop passes, survives a restart and holds on failures.

- **Start.** The loop step `pipeline.tick` runs after `_rank_triggers` and before the ready read, skipped while orch is stopping. Per repo with a `[repos.<db>.pipeline]` table, in `all_dbs()` order, it applies the requests of `orch pipeline`, then the start condition: spec records of the repo with `done` that the entry has not seen go into the `queue`, and a repo without an active run starts one for the oldest. The loop can also start a run for a free slot at `propose` when fewer than `max_changes` units are in flight and at least one is, or the last run set `skipped_propose` (ADR-0118). Before `propose`, a run from a change merge or a free-slot start counts the units in flight; with `max_changes` or more and no expedited candidate it skips `propose` through `plan` and logs `run <run> skips propose: <n> of <max> changes in flight (<names>)`. A run without a change merge skips `release`. On first sight the finished changes are only recorded. A run copies the configured `steps` and the base tip (`commit`).
- **One step per repo per pass.** `tick` runs the current step once through `run_step`, which calls the registered function from `hooks.STEP_KINDS` and turns every exception, invalid return or non-JSON `data` into a `fail` outcome. `done` advances `index`, `wait` keeps the step, `fail` holds. The ticket of the pass is dispatched afterwards, so a waiting step never blocks dispatch. Each repo is wrapped in `try`/`except Exception` (`pipeline <db>: tick failed: <type>`), and state is saved after each repo whose entry changed.
- **Holds.** A `fail` sets `state = "held"` and creates one hold ticket (`needs-human`, `human-task`, no `role:` label) found later only by its id in the entry, never by a label search. Closing it, or `orch pipeline resume`, runs the step again; `orch pipeline skip` continues after it. A hold counts no attempt, touches no other ticket and never stops the loop.
- **Confirmed closes (ADR-0047).** Any agent with `bd` can close a ticket, and the lifecycle guard covers only the run's own ticket. So when `_human` finds its waited-on ticket closed, or `_check_hold` the hold ticket closed or gone, `_close_needs_confirm` reads `closed_at` of the same `bd show` row (`_closed_at`, ISO 8601 UTC, unreadable or gone as `None`) and asks `agents.ran_during`. When it is True, the step does not advance or resume: the entry's `close_check` becomes `{"ticket": <id>, "state": "unconfirmed"}`, the waiting message, one log line and one notification (`notify.notify`, a failure only logged) read `pipeline <db>: <id> was closed while an agent run was running; run orch pipeline resume <db> to accept it`. The `resume` request sets it to `confirmed` (or clears it when it resumes a held run), and the next pass advances and clears it; `skip` and a reopened ticket clear it. `orch pipeline` is refused inside agent runs (REQ-159), so only a human confirms.
- **Requests, not writes.** The loop writes the run entry throughout a pass, and `save_state` merges per entry with "s wins", so `orch pipeline` never writes it: the writing forms add an entry under a new key in `pipeline_requests`, which `tick` applies in key order and removes. Different keys never conflict in the merge.
- **Steps.** `close-candidates` closes the candidates of the finished change (orch's own `proposed` record, else the `Candidates:` line of a hand-written proposal), each read again live as an open candidate. `command:<name>` renders the operator's command with orch's own values and runs it in a detached throwaway clone (`gitops.throwaway_clone`, no remote, removed afterwards) through `gitops.run_command`, which is the gate path (`gate_setup`, gate shell, orch's environment). `human:<name>` waits for a `human-task` ticket. `release`, `restart-self`, `propose`, `approve-proposal` and `plan` are described below. Plugins add step kinds with `hooks.step_kind`; the built-in names are reserved, and `orch run` exits 2 when a configured step resolves to no kind after `load_plugins()`.
- **Two kinds (ADR-0103).** `pipeline.Kind` makes one state machine serve two pipelines: the change pipeline (`pipeline`, `pipeline_requests`, `C.pipelines`) and the release pipeline (`release_pipeline`, `release_requests`, `C.releases`, log prefix `release <db>`, hold ticket `Release pipeline of <db> held at <step>`). `tick` runs the change kind, then the release kind, one step each per repo and pass, so a hold of one never holds the other. The release kind has no start condition from spec records: a run starts from `orch release start` (`release_requests`) or from a trigger in `release_triggers` (keys `<db>:<source>`, written by `trigger-release`, `gitops._after_merge` and `specs._finish` for a ticket flagged with the metadata `release_after_merge`; a key already present is not written again; the trigger waits for its change's record when `after` is set). Pending requests coalesce into one run; the run's commit is the base tip at its start. `follow-up` versions a recorded ticket only when its commit is contained in the run's tag.
- **The release.** Opt-in and resumable through `entry.release`: the version (`version_command`, or the towncrier rule from the fragment types and the highest reachable `vX.Y.Z`), then in an orch-owned linked worktree (`gitops.release_worktree`) the full gate, `towncrier build` and a commit `Release <version>` on `<chore prefix>/release-<version>` that may change only the changelog, then `merge_into` the release branch (guarded by `gitops.release_movable`, separate from `movable`, so `do_merge` can never move it), a new annotated tag `v<version>` (`gitops.create_tag`, after an absence check) and `merge_into` the base branch. When the base moves, orch merges it back in its own release worktree, checks that only changelog output changed, and moves the base by `merge_into`; a conflict holds for a human merge. No push.
- **The restart.** `restart-self` advances past itself, saves state and returns a `Restart`; `loop.run` releases the instance lock and re-executes `sys.executable -P -m beads_orch` with the same arguments (`os.execv` on POSIX, `Popen` plus exit on Windows). The new process logs the restart in `pipeline.note_start`. It runs only when no job runs (the scheduler starts no new job once a restart is asked for), so nothing of this process is in flight; a stop request cancels it, and a failed exec takes the lock again and holds. A command step that changed orch's installation (`agents.install_fingerprint` before and after) makes a following `restart-self` run in the same pass; any other next step holds and the loop stops, so no ticket runs on half-replaced code. The agent-run install check (REQ-19) is unchanged.
- **Proposals.** `propose` is a role of kind `work`; the pipeline only creates the batch's change ticket and, below it, the proposal ticket (`Propose <batch>`, `role:<propose_role>`, `branch:docs`; see [Ticket tree](#ticket-tree)) with orch's own `TEST:` line (the rendered `validate_command`) above the batch's candidates as one escaped JSON document. `flow.stage` gives an active run's proposal ticket stage 3, so it runs before new work and the WIP limit does not hold it. With `approve-proposal` in the steps the ticket gets `human_approval`, which `approval.forced` reads: `hold_for_approval` then holds the merge as with `require_approval = true`, and `_merge_pending_ready` skips it, so its recorded approval is merged by the loop. `plan` calls `specs.plan_change` (the folder part of `orch plan`) on the merged folder with the run's `change_ticket`, so the plan ticket goes below the change ticket.
- **The next batch.** `pipeline.next_batch` takes the batch of `orch pipeline start` at every level; at autonomy 3 otherwise the first batch of `candidates.rows` (expedited, pinned, agent order) not skipped (candidates in other repos, already proposed, all closed, blocked in Beads), and it waits while a ranking ticket is open. Before the ranking it takes a parked proposal that holds an expedited candidate, then the oldest parked proposal (see **Yield**).
- **Yield.** A run that started from a change merge or for a free slot and whose `plan` step waits for a change slot checks, before it waits, whether `next_batch` (its own batch treated as proposed) would take an expedited batch or parked proposal while no candidate of its batch is expedited. If so, it appends `{run, batch, proposal, change_ticket, at}` to `pipeline.<db>.parked` (at most 20), logs `pipeline <db>: run <run> parked: batch <b> yields to expedited batch <x>`, ends, and a run for a free slot starts at `propose` in the same tick. A later `propose` takes the parked proposal without a new proposal ticket (`resumed parked proposal <ticket>`); a parked proposal whose change ticket or candidates are closed is dropped (`parked proposal <ticket> dropped: <reason>`). A run of `orch pipeline start` never yields. ADR-0111.
- **Journal.** Every `done`, `fail`, `skip`, `resume` and `restart` appends a `pipeline` line to `runs.jsonl` (`journal.append_pipeline`); `orch metrics` ignores it.

## Ticket tree

Each change is one ticket tree, and each ticket is the parent of its reviews and defect fixes (ADR-0041). orch's hierarchy is the dotted id that Beads assigns to a ticket created with `--parent` (ADR-0012); the `parent` field is read only for `orch metrics`.

- **The change ticket.** The pipeline's `propose` step creates `Change <batch>` (an epic, `change:<batch>`, no parent, no `Spec:` or `TEST:` line) before the proposal, stores its id as `change_ticket` in the pipeline entry and links each kept candidate to it `related`; a refused link is only logged, a failed create holds the step (`change ticket not created: <type>`). `specs.plan_change` uses the given change ticket while it is open, else creates `Change <folder name>` for a first plan or for a folder whose epic is closed, and stores it as `change_ticket` and `epic` in the folder's record. A free-text `orch plan "<text>"` gets no change ticket.
- **Its children.** The proposal ticket, the `Plan:`/`Replan:` ticket, every ticket the planner creates (`$EPIC` is the change ticket) and the archive ticket. A plan of a folder whose record has a `change_ticket` is sent back, counting an attempt, when an accepted created id is outside it (`specs.outside_tree`), and `record_plan` takes the change ticket as the epic instead of inferring one. Candidates are not children; they are linked `related`.
- **A ticket's children.** `kinds.process_work` creates the review and the tester's defect fix below the ticket; the review rounds of `x.3` become `x.3.1`, `x.3.2`, … next to any replan sub-tickets. `s["reviews"]` stays the source of truth for which ticket a review belongs to. A fix below its ticket gets no `blocks` dependency, because the open-sub-ticket hold already keeps the tester ticket waiting.
- **Labels.** `beads.create_child` creates the proposal, the folder plan, reviews and fixes with `--no-inherit-labels` and only orch's labels (a review or fix adds the `change:` label of its ticket); the archive ticket also passes `--no-inherit-labels`. So a review never inherits a `role:`, `needs-human` or `ready-to-merge` label of its parent.
- **Priority of tickets that hold a change merge (beads-orch-hfyu).** The archive ticket, the `Pay test debt of change` ticket and the base-conflict resolution ticket block the change merge, so they take the change's priority, not a fixed one: the epic's priority, or the highest priority (lowest number) among the change's recorded tickets when that is higher. An expedited change (an `orch expedite` mark on the change's name, or on its epic) gives priority 0. `gitops.merge_priority` computes it; `specs.sync_specs` files the archive ticket with it and, on every pass, raises an open archive ticket that is still lower (`gitops.raise_priority`, never lower), so a later rise of the epic's priority reaches it at the next pass. Priorities that cannot be read are ignored; 2 applies when none is known.
- **Fallback.** When `bd` refuses the parent (for example by depth), `create_child` logs `<parent>: child "<title>" not created below <parent>: <error>`, creates the ticket as before (a review or fix under `root_of(tid)`, a proposal or plan without a parent, labels inherited as before) and links it `related` to the intended parent. A fallback fix keeps its `blocks` dependency.
- **Left out.** Questions, security-measure plan tickets, decision tickets, pipeline hold tickets, `human:` tasks and the ranking ticket keep their place and label inheritance: a question or measure plan below the ticket it blocks or waits for would form a cycle, and holds and human tasks would keep the change from finishing.
- **Planned tickets.** After every plan and replan run, orch removes `beads.HOLD_LABELS` (`needs-human`, `awaiting-review`, `ready-to-merge`, `awaiting-repo`) from the tickets the run created below the run ticket (or, for a measure plan ticket, below its change epic), and logs `<id>: removed inherited <label> from <sub>`. When the pre-run ticket list is unavailable, it removes none and logs `inherited hold labels not checked`. It never removes `human-task` (REQ-36 d). For a replan it removes `role:replan` as before.
- **Earlier changes.** Records and pipeline entries without `change_ticket` keep their inferred epic, `related` links and no tree check; existing tickets are never re-parented or relabelled.

Open review and fix children hold their ticket like any open sub-ticket (ADR-0012 unchanged); closed ones never do:

| Place | With review and fix children |
|---|---|
| `loop.dispatchable` | an open review exists only while the ticket has `awaiting-review`, which already holds it; an open fix holds the tester ticket as the `blocks` edge did |
| `gitops.do_merge` | the review is closed (`Approved`) before the merge; `orch approve` needs `ready-to-merge`, which only an approved review gives |
| `bd close <ticket>` | the merge close follows a closed review; a review superseded by a base conflict, or by `integration-conflicts` (ADR-0038), is closed before its ticket; a human must close an open review before its ticket |
| `specs._late_children` | reviews were already below the root epic; no change |
| `config.root_of`, `flow.trees`, `orch metrics` | a top-level ticket is now the root of its reviews, so they share its tree |
| `gitops.change_of` | the change ticket is the record's epic, so everything below it belongs to the change |
| `specs.accepted_issues`, replan `depends_on`, `agents._change_tickets_section` | reviews are never in `created`; descendants are already rejected or left out as relatives |
| `bd ready` | an open parent does not hide its children |

## Creating tickets once (`orch-key`)

Every ticket that orch itself creates goes through `beads.ensure_ticket(db, key, ...)` or `beads.create_child(..., key=...)`; a test (`test_every_orch_created_ticket_goes_through_a_key`) fails on any other `bd_create` or unkeyed `create_child` outside `beads.py`, except `orch plan`, which files the ticket a person asked for. This covers pipeline holds, human tasks, follow-ups, change and proposal tickets, plan, archive and change tickets of spec folders, reviews, defect-fix children, merge-conflict tasks, questions and their system mirrors, decision records and their documentation tickets, work-package epics, threat-model tickets, security-measure planning tickets, candidate splits, bug-batch epics and rankings, `orch backlog` findings, flaky-test notes, and gate and test debt tickets.

A key built from free text (a threat, a list of measures, a candidate title) carries `key_part(text)`, a digest of that text, so two different requests never share a key.

The key names the logical operation, for example `human:<run>:<index>:<step>`, `review:<ticket>:<round>` or `flaky:<repo>`. orch appends the line `orch-key: <key>` to the description and, before creating, looks for a ticket with that line. A crash between `bd create` and saving state therefore finds the ticket again after the restart and adopts it instead of creating a second one.

- A failed lookup raises and creates nothing; the caller keeps its hold or retry behaviour and tries again on the next tick.
- Human steps, follow-ups and similar one-off tickets search all statuses (`closed_ok=True`): a human may close the task while orch is down, and the replay must not recreate it.
- Keys of operations that can recur (a new hold at the same step, a new conflict task, a new review round, a new flaky-test entry after the ticket was closed) search open tickets only (`closed_ok=False`), so a new episode gets a new ticket.
- Tickets from before the marker (an `orch backlog` finding, the flaky-test ticket) are still found by their old title rule, passed as `legacy=`; no ticket is duplicated by an upgrade.
- An adopted child counts as created below its parent only if it really is a child of it. A ticket that an earlier run created through the ADR-0041 fallback is reported as placed elsewhere and gets its `related` link again.
- Never remove the `orch-key:` line from a description by hand while the operation is still pending.

## Role catalog and cross-family reviews

ADR-0027; configuration in [extending.md](extending.md#the-role-catalog-adr-0027).

- **Catalog rendering.** `agents.render` fills `$ROLES` only when the prompt's template uses it (the bundled `planner.md` and `replanner.md`). `agents.role_catalog(db)` takes `config.catalog_roles(C, level_of(db))` (kind `work` or `plan`, the repo's level, not `plannable = false`, not a pipeline's `propose_role`, a description or a `config.DEFAULT_DESCRIPTIONS` entry) and keeps the roles with at least one available tool (no `cmd`, or `util.program_path(cmd[0])` finds it). One line per role in `[roles]` order, nothing cached, substituted in the one `safe_substitute` pass; without a role the text is `- (no plannable roles configured)`. Paused providers do not change the catalog.
- **Review tool choice.** `process_review` calls `_select_tool(..., avoid_family=review_avoid_family(s, db, rc, tid))`. `review_avoid_family` is None unless the review role has `cross_family = true` and the implementation ticket's last `session.tool` is a configured tool; then it is that tool's `strategies.effective_family` (family, else the strategy's default family, else the provider). `choose_tool` keeps the review ticket's own last tool while its provider is free, else takes the first free tool of another family, else the first free tool (logged `<rid>: no <role> tool outside family <f> available, using <tool>`). A review is never held for lack of another family. Inputs are only `orch.toml`, the paused set and the session tools orch wrote.
- **Model tiers (ADR-0088).** Tool choice runs over `kinds.usable_tools(rc)`: `config.role_tools(rc, cfg)`, which for a role with `tier` is the listed tools plus the derived tools (`config.derived_tools`, every other tool that meets the role's `tier` and `needs`; a review role's list is sorted lowest tier first), minus derived tools whose program is not on `PATH`. For a review role with `tier`, `kinds.review_floor` returns the tier of the implementation ticket's last session tool (the role's tier when unknown or lower), and `choose_tool(..., floor=...)` takes the first free tool of the first non-empty group: the review's own last tool; tier at or above the floor and another family; tier at or above the floor; any tool. The choice reads only configuration, `PATH`, the paused set and the session tools orch wrote.
- **Recording the reviewer.** After a valid review result `process_review` appends `kinds.review_note(tool)` to the review ticket (`beads.notes_append`; a `bd` failure is logged). On approval it sets `review_tool` in the implementation ticket's entry before `_merge_with_marker`.
- **The merge trailer.** `do_merge` passes `gitops.review_trailers(st)` to `merge_into`: `Reviewed-by: <coauthor>` of the reviewing tool, or nothing. The change merge and the release merges pass no trailers. The branch still moves only by the compare-and-swap of `_move_branch`.
- **Doctor.** `role-escalation` and `role-catalog` are host checks over `ctx.cfg`; they only warn and write nothing.

## Dispatcher lifecycle

### Start

1. `orch run` acquires the **instance lock** (`<data>/orch.lock`, OS advisory byte-range lock: `msvcrt.locking` on Windows, `fcntl.flock` on POSIX).  If another instance holds the lock the command prints the holder's PID, hostname and start time then exits 2.  The file is never deleted; a leftover file with no OS lock never blocks a start.
2. **Preflight** (`preflight.check`) verifies that every program referenced by configured roles (`bd`, `git`, and each role's agent tool) is on `PATH`, and that the configured gate shell (`[general] gate_shell`, default `bash -lc`) resolves, runs, and honours the subprocess working directory; the resolved shell is logged.  All failures are printed together before exiting 2.
3. Plugins are loaded and git `info/exclude` entries are ensured. The **temp sweep** (`loop._sweep_temp`, ADR-0042) removes the stale run dirs of `[workspace] temp_root` (default `<root>/.orch-tmp`): entries named `<gate|agent|files|index>-<pid>-<16 hex>` whose pid is this process's (no run exists yet) or no live process, i.e. what a killed gate, agent or orch left (`removed <n> stale temp dir(s) under <root>`). Dirs of another live orch process and entries with any other name are kept and logged. `Config.load` rejects a `temp_root` that equals or contains the workspace root, the system repo, a worktree, snapshot, data or repo directory or the system temp dir. Links are removed, never followed; the system temp dir is never read; a failure is logged and never stops the start.
4. **Crash recovery**: every entry of `runs` in `state.json` (and the single `running` marker of an older orch) is inspected. Each named ticket that is not closed and carries no hold label is reset to `open` without counting an attempt (`recovered interrupted run: <ticket>`), and the entry is removed. Before creating a review, orch records the pending request in `pending_reviews` of `state.json` (title, review role, description head, time); it removes the record once the review mapping and `awaiting-review` are saved. Before the reset, an open review matching a leftover record (same title, review role and description head, created since the record, wherever it was placed, including the ADR-0041 fallback placement, and independent of Beads metadata support) is adopted instead: the mapping is saved, then `awaiting-review` is written, then the pending record is removed (`recovered interrupted run: <ticket>, adopted review <id>`); this also covers a ticket that already carries only `awaiting-review`. Several candidates leave the ticket `needs-human`; a failing `bd list` or `bd show` aborts the start with the entry kept, so the next start retries. The PID is not checked: only `orch run` writes the entries, and only while it holds the `orch.lock` flock, which the new run now holds, so any entry found at startup is stale (PIDs are reused, notably after a container restart). The PID stays in the entry for diagnosis.  Any other `in_progress` ticket that carries a `role:` label but no hold label is logged as *possibly orphaned* (recorded tickets are excluded from this list). The temp sweep of step 3 runs before any job, and every run dir of this process carries its pid, so the sweep needs no list of live runs.

### Graceful shutdown (two-step Ctrl+C, REQ-9)

| Signal | Effect |
|---|---|
| **First** Ctrl+C (SIGINT; also SIGBREAK on Windows) | Sets `stop_requested`, wakes the idle-poll sleep, and logs "stopping after \<tickets\>", naming the ticket (or the keys) of every running job.  The scheduler starts no job and no waiting start; every running job finishes and saves its result normally.  `orch` then exits **0** once no job runs. |
| **Second** Ctrl+C (while a job runs) | Stops every running agent and gate through the registry of running process groups, sets the ticket of each ticket job back to `open` without counting an attempt, removes the jobs' `runs` entries, saves the state and exits **130**. A stopped merge or pipeline step has moved no branch (the compare-and-swap comes after the gate) and runs again at the next start. |

When no job runs the first Ctrl+C takes effect immediately and `orch` exits 0.

**Job failures and restarts (ADR-0046).** An unexpected error in a job is logged as `<ticket or kind>: job failed: <type>` with the traceback; the job's `runs` entry stays, so the next start recovers its ticket. orch starts nothing more and exits **1** once the other jobs ended; they are not stopped. `InstallChanged` and `CalledProcessError` are still handled inside the job. When the pipeline asks for a restart, the scheduler starts no new job and re-executes orch once no job runs.

### Crash recovery

If `orch` is killed or crashes while jobs run, the OS releases the advisory lock automatically (no cleanup required).  The next `orch run` reads the `runs` entries (and an old `running` marker) from `state.json` (stale because the lock is held, regardless of whether a PID is alive), resets each recorded ticket to `open`, and removes the entries before starting the loop. It then resets every `in_progress` ticket whose assignee is this instance's id and that no running job owns (the claim, ADR-0081) to `open`, clears the assignee, counts no attempt and logs `recovered interrupted run: <id> (claim)`; `shared.migrate` runs after that.

### Possibly-orphaned tickets

On start (and via `orch status`) any `in_progress` ticket with a `role:` label and no hold label — other than the ticket just recovered — is reported as *possibly orphaned*.  This can occur when a worktree is deleted by hand or a dispatcher is killed before saving its result.  Inspect them manually; `bd update <id> --status open` returns a ticket to the queue. A ticket whose assignee is another `orch-<12 hex>` id is listed as `claimed by another orch instance <id>` and left unchanged, and `orch status` shows the same; a ticket claimed by a person is never touched. `bd update <id> --assignee ""` frees a claim.

## Agent contract

The dispatcher gives an agent:
- a prompt (role prompt + project role notes + ticket context),
- a working directory,
- the environment variables `ORCH_DB`, `ORCH_TICKET`, `BEADS_DIR`, `ORCH_AGENT_CONFIG`, `ORCH_RUN_ID` and `ORCH_RESULT_FILE` (the absolute path of the result file orch reads, where `orch-agent result` writes), with `<data_dir>/bin` (the `orch-agent` wrapper) first on `PATH`. `ORCH_CONFIG` is not passed (see "Agent environment" in [extending.md](extending.md)).
- a session id: each run gets one. Tools with the `claude-code` strategy (the default for a `claude` program; `agent = "generic"` opts out) get `--session-id <uuid>` on the command and `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` in the environment. Strategy variables cannot override `ORCH_*`, `BEADS_DIR`, `PATH` or the scrubbed names.

The agent answers with `.orch-result.json` in its working directory. Known fields:
- `status`: `done`, `failed`, `defect`, `approved` or `changes_requested`
- `summary`, `origin`, `created`, `findings`, `defects`, `new_mitigations`, `new_threats`, `requirements`. A `new_threats` entry is a string or an object with `threat` (text), `system` (true routes it to the system repo with `role:system-security-arch` in a multi-repo workspace) and `pre_existing` (optional; only the JSON value `true` marks a pre-existing threat).
- `decision`, for architect results: one object `{text, adr, areas, supersedes}` (checked by `decisions.check`; see [Result file](reference/result-file.md#decision) and [Decision records](extending.md#decision-records-adr-0074))
- for answerers: `option`, `answer`, `general`, `escalate`, `reason`, and the optional `depends_on`, a list of ticket ids (at most 20, same repo, open, same change or epic as the ticket the question blocks) that this ticket waits for; validated like the replan field, ignored when `escalate` is true (ADR-0096)
- for planners with spec input: `spec_tasks_covered`, `spec_tasks_skipped`, `spec_tasks_withdrawn` (delta plans)
- for replans: `depends_on`, a list of ticket ids of the same change that the replanned ticket waits for (each id is validated; a rejected one is logged and skipped; `orch-agent result` accepts only a list of strings)

Anything else is ignored. A missing or unparsable file counts as a failed run.

A non-system, non-pre-existing threat from a review of a ticket in an integration change whose merge has not started is filed below the change's epic and merged with the change; it holds the change merge until closed. Other threats are filed at the top level on the base branch.

### Prompt budget

Every start prompt of the kinds `work`, `plan`, `replan`, `review` and `answer` is held to a budget derived from the context window of the tool that runs it ([ADR-0107](adr/0107-prompt-budget.md), `budget.py`). Nothing is summarised by a model; the same inputs always give the same prompt.

- **Estimate.** `ceil(bytes / 4)` of the UTF-8 text. No tokenizer is used.
- **Budget.** `floor(context_tokens * prompt_share_pct / 100)` of the run's tool. `[tools.<name>] context_tokens` defaults to 128 000 and `[general] prompt_share_pct` to 10, so the default budget is 12 800 estimated tokens (51 200 bytes).
- **Caps.** Parts that grow have a cap in estimated tokens, tunable per repo with `[repos.<db>.prompt_caps]`: `ticket-notes` 1 500, `answers` 3 000, `findings` 2 500, `history` 1 000, `change-tickets` 1 500, `role-notes` 2 000, `spec` 4 000, `decisions` 3 000, `memory` 1 500.
- **Cuts.** A cut drops whole lines from the less relevant end of the part's body and keeps its heading. If the capped total is still over the budget, orch cuts further in the order `memory`, `change-tickets`, `history`, `role-notes`, `decisions`, `ticket-notes`, `spec`, `answers`, `findings`. The core (role prompt, ticket title and description, gate command, earlier-attempt refs) is never cut.
- **Marker.** A cut part gets one orch-written line under its heading, `[cut by orch: <kind> <orig> bytes, kept the <newest|first> <kept> bytes, <n> lines left out; full text: <where>]`, and a cut that leaves a code fence open is closed.
- **Refusal.** If the core alone does not fit, the run does not start. The ticket goes to needs-human with the reason `ticket context <N> KiB over the budget <M> KiB of tool <T>; split or compact the ticket`. That counts no attempt and is not an environment or tool failure.
- **Tool skip.** Before the claim, tool selection treats a tool whose budget is below the ticket's core size as unavailable for that ticket only. If no tool of the role fits, the refusal above applies; if only paused tools fit, the ticket waits.

`orch prompts show` prints the part sizes, cuts and the budget, and the run journal line records `prompt` (see [Custom prompts](extending.md#2-custom-prompts)). orch rewrites the notes of the flaky-test ticket as a per-test summary so that they stay small.

### After the run

After every run (exit, timeout or interrupt) orch ends the agent's process group (POSIX) or process tree (Windows). On Linux it also ends processes that detached from the group, for example a background dispatcher: it scans `/proc/<pid>/environ` of the user's own processes for the exact entry `ORCH_RUN_ID=<run id>`. Each match gets SIGTERM, and SIGKILL after 5 s if it is still alive. Every process is logged with the ticket, PID and the first 200 characters of its command line, and the ticket's history gets a summary.

Limits: on macOS and Windows only the agent's process group/tree is ended, because there is no environment scan. On Linux, a process started with a cleared environment escapes the scan. OS-level isolation is tracked in beads-orch-yjj.

The order after every run is: end leftover processes, restore the ticket, check the install, then read the result file.

**Inherited `role:replan`.** `bd create --parent` copies the replanned ticket's labels, so a replan's sub-tickets would carry `role:replan` next to their own role and be replanned again. After a replan run orch removes `role:replan` from every ticket below the replanned ticket that is listed in `created` or that did not exist before the run (an unlisted descendant included), if it has another `role:*` label. A sub-ticket whose only role is `role:replan` keeps it, so an intentional replan child must have `role:replan` alone.

**Ticket lifecycle guard.** Before the run orch snapshots the run's ticket. Afterwards it compares the guarded fields with the snapshot and restores any change: `status`, `assignee` and the orch-owned labels `role:*`, `awaiting-review`, `ready-to-merge`, `needs-human` and `awaiting-repo`. Other labels are not guarded. Replan runs are the exception: they keep their `role:*` changes, because a replan legitimately re-routes the ticket. Only the run's own ticket is guarded; other tickets are not. A reopen leaves a `Reopened` event in Beads, which stays there after the restore. Every restore is logged and recorded in the ticket's history. Agents that claim or close their ticket usually do so because of the Beads session hook (`bd prime`) or the Beads block in `AGENTS.md`, which tell them to claim and close work.

`orch pending` and `orch status` also list closed tickets that still carry `ready-to-merge` or `awaiting-review`, i.e. closed tickets with unmerged work.

## Failure classification

Every failure is classified by `failures.py` — the single point of truth — into a *kind* that determines the recovery path.

### Attempt gate and merge gate

- The **attempt gate** runs after a work run (unless the role has `run_tests = false`). It runs the
  ticket's gate command (ADR-0082: its Beads metadata key `test`, which wins; else the first `TEST:` line of its description, see [Gate command field](beads.md#gate-command-field)), else the repo's `attempt_test_command`, else the repo's `test_command`;
  with all three empty there is no gate.
- The **merge gate** (`do_merge`) runs the command of its scope (ADR-0028): `integration_test_command`
  for a ticket merge into a change's integration branch (scope `integration`; empty or unset
  means `test_command`), and `test_command` for a ticket merge into the base branch, the change
  merge and the release gate (scope `full`). The ticket's gate command is used only when the scope's
  command and `test_command` are empty; with all empty there is no gate. `attempt_test_command`
  never narrows the merge gate.
- The repo's `gate_setup`, if set, is composed before either command and runs in the same shell
  (ADR-0011). Both gates run in the ticket's worktree.
- Each gate execution logs `<tid>: <stage> gate started` (stage `attempt` or `merge`) and, when it
  ends, `<tid>: <stage> gate passed in <n> s` (or `failed`, `timed out`, `failed (env)`), with
  `, rerun started` appended when a rerun follows. The rerun logs `<tid>: <stage> gate rerun
  passed in <n> s` (and the other outcomes). A reused gate logs only the unchanged line
  `<tid>: gate skipped, passed on <commit> with the same tree and command`. Each execution, rerun
  and reuse also appends a gate line to the run journal (ADR-0022); with `journal = false`
  only the append is skipped.
- Either gate may be skipped by gate reuse (below). This amends ADR-0011 Decision 4; see
  [ADR-0013](adr/0013-gate-stages-reuse-and-rerun.md).

### Gate scopes and data files

`gitops.run_gate(db, i, path, merge=False, st=None, *, scope="full", changed_base=None)` gates
one of three scopes (`gitops.SCOPES`): `attempt` (every attempt gate), `integration` (a ticket
merge whose target is a change's integration branch) and `full` (a ticket merge into the base
branch, the change merge, the release gate). `do_merge` passes `integration` when `change_of`
found the ticket's integration record and the target is not the base branch, else `full`, with
`changed_base = refs/heads/<target>`; `_merge_change` passes `full` against
`refs/heads/<base>`; `release_gate` is always `full`. The scope comes only from orch's state and
merge target, never from ticket text, labels or result fields. A merge gate with another scope
raises `ValueError`.

- **Environment.** `gitops.gate_files(path, scope, *, changed, changed_base, report)` builds the
  gate's `GateFiles` once per `_execute_gate` call, before the first run, and
  `remove_gate_files` removes them in a `finally` after the last run (a failed removal is only
  logged). Every gate gets `ORCH_GATE_SCOPE`. Merge and release gates get `ORCH_GATE_CHANGED`, a
  0600 file from `tempfile.mkstemp` outside the worktree with the NUL-terminated output of
  `git diff --name-only -z --no-renames --no-ext-diff <changed_base>...HEAD --` (argv list, run
  after the target was merged into the gate's worktree); the release gate's file is empty, and
  any diff failure writes the single entry `*`. Merge and release gates, but not reruns, get
  `ORCH_GATE_REPORT`, an empty directory from `tempfile.mkdtemp`. The variables reach the gate
  shell through `_gate_once(..., env=...)` as `extra_env`; the command string and the shell's
  argv never contain a path name. A creation `OSError` fails the gate as `env`
  (`gate data files not created: <error>`) before the command runs. The doctor probe and
  pipeline `command:` steps are not gates and get none of these variables.
  Gates and agent runs also get fixed `COLUMNS=200` and `LINES=50`, keeping width-dependent output
  stable regardless of the terminal orch runs in.
- **Temp dirs (ADR-0042).** "Outside the worktree" means below `[workspace] temp_root`
  (default `<root>/.orch-tmp`, a sibling of `worktree_root`), never the system temp dir:
  `gate_files` puts both files into one `files-*` directory that `remove_gate_files` removes
  after them, `gate_tree` its temporary index into an `index-*` directory, and every
  `_gate_once` call (each gate run and rerun, pipeline `command:` steps, the doctor probe)
  creates a `gate-*` directory with the status file and a `tmp/` child that the gate shell gets
  as `TMPDIR`, `TEMP` and `TMP` through `extra_env` only. Every directory is removed in a
  `finally`, also after a timeout (the process group is already killed); a removal error is
  logged (`temp dir not removed: …`), never raised, and the next `orch run` start sweeps what is
  left. So a killed gate's pytest basetemp or tool cache never stays behind. When the directory
  cannot be created, orch logs it and the run uses orch's own temp dir, as before.
- **Report summary.** After the first run of a merge or release gate, inside the `report`
  callback (whose failure `_execute_gate` logs and ignores; in `release_gate` inside a `try`),
  `journal.junit_summary(directory)` reads the JUnit XML files in the report directory: at most
  16 regular non-symlink `*.xml` files of at most 8 MiB, opened with `O_NOFOLLOW`; NUL bytes,
  non-UTF-8, an XML declaration naming another encoding and `<!DOCTYPE` refuse a file, and any
  parser error skips it. It streams `testcase` elements with `xml.etree.ElementTree.iterparse`
  and keeps only `name`, `classname`, `file`, `time` and the `failure`/`error`/`skipped`
  children, with strings cleaned of control characters and cut to 300 characters. The result is
  the gate line's optional field `tests` (`count`, `failed`, `skipped`, `seconds`, up to 20
  `slowest`, 30 `files`, 30 `groups`; shape in
  [extending](extending.md#journal-fields-scope-and-tests)). A problem is logged once as
  `<tid>: gate report: <problem>` from fixed words and counts only. The summary never changes
  the gate's result, which is the exit status alone.
- **Journal.** `journal.append_gate(..., scope, tests=None)` writes `scope` on every gate line
  (a rerun or reused line carries the scope of its gate). `journal.gate_scope(line)` reads an
  older line without `scope` by its stage (`merge`/`release` → `full`, `attempt` → `attempt`,
  `rerun` → the stage it reruns). `orch metrics` prints the table `scope` (`journal.scope_rows`),
  with gate medians split by worker count and niceness (ADR-0049); `orch metrics --tests` prints
  the tables `tests`, `files`, `groups` and `trend`
  (`journal.test_tables`). The `budget` table compares each change's last passed full merge gate
  with the last passed full merge gate before its first; it uses the whole journal for the
  reference, including gates before the `--since` window. Each gate line also records
  `gate_workers` (integer ≥ 1 or `null`) and `nice` (0–19). `journal.gate_profile(line)` reads
  older lines with missing fields as `(workers auto, nice 0)`; malformed values match no profile.
  Budget wall deltas and noise compare only gates with the same worker count and niceness
  (ADR-0049).
- **Debt check.** In `loop.run`, right after `_merge_pending_ready(s)` and before the
  `save_state` that follows it, `loop._gate_debt(s)` runs for each repo with `gate_target_s`
  while the journal is on. It rereads the journal only when the file's size or mtime or the
  configuration changed since its last clean pass. Per repo, `journal.debt_window` takes the
  last `gate_target_window` passed full merge gates newer than `gate_debt[<db>].filed`; when
  there are enough, their median exceeds the target and no open issue of the repo has the label
  `gate-debt`, orch files `Reduce gate time of <db>` (labels `gate-debt` and
  `role:<gate_debt_role>`, the fixed text of `loop.gate_debt_text` with the newest `tests`
  summary as an indented `json.dumps` block, so no line can start with `TEST:`; the text opens with `## Gate debt`, the heading of the tester prompt's gate-debt mode, asks for no full-gate run because `orch metrics --tests` measures after the merge, and names the previous debt ticket when it was closed `no change: already on <base>`) and records
  `{"ticket", "filed"}` in `gate_debt`. Each repo runs in its own `try`; a failure is logged
  (`<db>: gate debt check failed: …`), writes no state and is retried on the next pass, so the
  check can never stop the loop. The debt median uses only counted gates with the newest gate's
  worker count and niceness (ADR-0049). The doctor repo check `gate-target` warns when a target is
  set with `[general] journal = false`.
- **Test budget.** After a successful change merge, `gitops._merge_change` compares the change's
  last passed full merge gate with the last passed full merge gate before its first gate. It
  stores the result in the spec record's `test_budget` field. When `test_budget_s` or
  `test_budget_e2e` is exceeded, orch adds a note to the epic and files
  `Pay test debt of change <name>` with labels `openspec-candidate` and `test-debt`, without a
  `role:` label. The time budget compares `test_budget_s` with estimated gate time `est_s`; `added_s` and `noise_s` are reported only. `orch metrics --tests` after merge is authoritative. `gitops._test_budget` looks up own candidates through `gitops.change_candidate_ids`, records `Test debt measured` on the epic, then records any exceeded-budget note and annotates or files a candidate. Candidate ids come from `gitops.parse_candidates_line`, `_hand_written` and `change_candidates`; own candidates are skipped because the change closes them. The candidate does not include a gate command. `journal.test_budget` computes `est_s` and `noise_s`; `journal.test_tables` and `cli._metrics_tests` expose both `budget` columns.
  The check is guarded: a failure is logged and cannot change the merge, epic close or `merged`
  event. The comparison is noisy, and an agent can suppress a new candidate by creating an open
  `test-debt` issue (R-138 and R-139, accepted); it is advice for candidate ranking, not a merge
  guard. The `test-budget` doctor check warns when a budget is configured without journaling or
  integration branches; it never fails.

### Gate phases and the hang check (ADR-0108)

- **Phase file.** Every local gate run gets `ORCH_GATE_PHASES`, the path of an empty regular file in
  the run's own temp dir (outside the worktree, removed with it). A gate command in any language may
  append the lines `begin <name>` and `end <name> <rc>`; orch never parses the command string. orch
  reads the new bytes once per second while the gate runs and once at the end, and stamps each line
  with its own clock, so the gate never supplies a time.
- **Bounds.** orch reads at most 64 KiB and keeps at most 50 phases. It accepts only the two line
  forms, with names matching `[A-Za-z0-9_.:/-]{1,80}` and an `rc` from 0 to 255, and drops every
  other line (the count is logged once). A missing, unreadable or non-regular file means no phases.
  Phase data never changes a gate's result, its reuse fingerprint or its recorded command.
- **`setup` and `check` markers.** When the repo sets `gate_setup` or an `attempt_check_command`,
  orch's own gate script writes the phases `setup` and `check`.
- **Journal.** A gate line gets `phases` (`name`, `start`, `end`, `duration_s`, `rc`, in `begin`
  order) only when at least one phase was read. `orch metrics` shows them in a gate-phase table
  (`metrics-phases.csv` with `--csv`); a gate-debt ticket carries the phase medians.
- **Hang check.** A local gate is hung when it has run longer than `gate_hang_factor` times its
  usual duration (the estimate; with no estimate this condition always holds) and the CPU time of its
  process group, read from `/proc`, grew by less than 1 % of one CPU over the last
  `gate_hang_idle_s` (default 600; `0` turns the check off). Without `/proc` readings, and for
  remote gate backends, the check is off and `timeout_s` applies. orch then ends the process group
  as on a timeout.
- **Report.** The journal line keeps outcome `timeout` and adds `hang` (`idle_s`, `after_s`); every
  local gate line records `idle_max_s`, its longest stretch below the CPU threshold. The log line
  and the finding say `gate hung: no CPU for N s after M s (usually X)`.

### Gate reuse

Per ticket, `state.json` keeps two optional fields:

- `gate_ok`, the last gate that passed **without** a rerun: `tree` (git tree id of the checked
  code), `fingerprint` (SHA-256 of `[*gate_shell, gate_setup, command]`, with `"integration"`
  appended for an integration-scope gate only, so an integration pass is never reused by a full
  gate while records of `full` and `attempt` gates keep their old fingerprint; ADR-0028), `command`, `commit` and
  `rerun` (always `false` in a written record). `run_gate` writes it after a green run without
  rerun. At an attempt the commit is filled from `HEAD` after the gate (orch commits before the
  attempt gate, step 3 of [A ticket's life](#a-tickets-life)); at merge it is the worktree `HEAD`.
- `last_gate`, written on every attempt-gate outcome (also a skip, a rerun pass, and a role with
  `run_tests = false`): `command` (empty when no gate ran), `commit` (empty when the gate failed),
  `passed` and `rerun`.

Before a gate runs, `run_gate` computes the worktree tree id (`git add -A`, then
`git write-tree`). When the tree and the fingerprint equal those of `gate_ok`, the gate is skipped
and logged as `<tid>: gate skipped, passed on <commit> with the same tree and command`; it counts
as passed. This is how a merge retried after a `checkout` fault does not run the full suite again.
A missing or malformed record, or a failing tree computation, means "no match": the gate runs. A
failed gate leaves an older record in place. The per-repo switch `reuse_gate_results` (default
`true`) turns the skip off; the record is still written. After a send-back an attempt that left
tree and base unchanged never reaches the gate, so it is neither gated nor reused: it fails as
`no change after send-back` (ADR-0018 Decision 6, amending ADR-0013 Decision 2).

Why skipping is safe: the tree id covers every tracked and every untracked, non-ignored file the
gate can read, and the fingerprint covers everything orch passes to the shell. What neither covers
(venv, installed tools, network, git-ignored files) is environment, which the gate already treats
as such. The per-run temp dir (ADR-0042) is environment too: it is fresh and empty for every run,
lies outside the worktree (so `git add -A` never sees it) and reaches the shell only as
`TMPDIR`/`TEMP`/`TMP`, never in the command text or `gate_setup`, so a new path per run changes
neither the tree id nor the fingerprint. `state.json` lives in `.orchestra/` of the system repo and only orch writes it; agents
have no orch command that writes ticket state.

Reviewers get the outcome as `$GATE_RESULT` in the review prompt, built from `last_gate`
(passed on `<commit[:7]>`, passed on rerun, or no gate ran), and no longer rerun the full gate.
The prompt is the same in every round: it includes no findings, earlier attempts, round count or
earlier verdict (ADR-0036). Later commits on a ticket branch are named by their reason or
`Continue work on <id>`, including after requested changes.

### Gate rerun and flaky tests

A failed gate is rerun once when all of these hold: the first run exited non-zero, it did not time
out, the gate setup did not fail, `classify_gate` says `code`, and the repo's `gate_rerun` is
non-empty. The rerun runs `gate_rerun` (after `gate_setup`) in the same worktree with the same
timeout. orch decides only by exit statuses (REQ-6); the operator writes the command that reruns
what failed.

**Named failing tests (ADR-0018 Decision 7).** For display, orch reads test ids from pytest's
short summary in the failing run's whole output: lines matching `^(FAILED|ERROR) (\S+)`, ids of
at most 200 characters from `[A-Za-z0-9_./:\[\]-]`, at most 10, in order, without duplicates.
The ids are untrusted text: they appear in findings, history, logs and the flaky record only and
are never executed, passed as an argument or used to select tests. A code failure reads
`Acceptance gate failed (<cmd>). Failing tests: a, b. Reproduce with: <cmd>.` followed by the
output tail (without ids the `Failing tests` sentence is left out). A timeout keeps the output
read so far: `Acceptance gate timed out (<cmd>) after <timeout_s> s; last output:` and the last
2500 characters.

- **Rerun passes:** the gate counts as passed (no attempt counted, nothing sent back), but no
  `gate_ok` is written, so the next gate on the same tree runs again. orch logs
  `<tid>: gate flaky: <ids or "names not found"> (<command>)`, adds
  `Gate flaky: <ids or "names not found"> (<command>)` to the ticket's history, emits the
  `gate_flaky` event (`db`, `ticket`, `command`, `output`, `tests`) and records the pass in the
  one open backlog ticket `Flaky tests in the <db> gate` (P3, bug, label `backlog`): it is
  created when absent, and each flaky pass appends an entry, headed by the ids when there are
  any, with `bd update --append-notes`. A failure to record is logged
  (`could not record flaky gate`) and never changes the outcome.
- **Rerun fails:** the reason holds both output tails and `Rerun failed (<gate_rerun>)`; a rerun
  that times out says `Rerun timed out (<gate_rerun>)`; a rerun environment or setup failure is
  `env`, as for a first run.

### Gate backends (ADR-0079)

`run_gate` and `release_gate` still select the command, check reuse and create the data files. They then call `gatebackends.run_stage` with the stage (`attempt`, `integration`, `base` or `release`) and a `Request`. `run_stage` runs the stage's backends from `[repos.<db>.gate_backends]` in order (default `["shell"]`) and stops at the first result that is not `pass`. A local backend's `argv` is run by orch (`run_local`: temp dir, admission, process group, `nice`, timeout, readings), then `parse` is read through `read_result`. A remote backend is submitted for the worktree's commit and polled; a fallback (`wait`, `local`, `ask`) never counts as a pass. A backend that raises, is not registered or is not available gives `env`. orch then reruns, counts flaky passes, writes the journal line (with `backend` and `steps` for non-shell stages) and the send-back as for the shell gate. `orch gate run` builds the same request and calls the same backends without writing state.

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
- **Manual pauses and dispatch hold:** `orch pause <provider>` adds a `manual` provider pause; `orch pause --all` holds new ticket dispatch and agent runs until the given end or `orch unpause`. Active approvals and pauses appear in `orch status` and `orch pending`. `orch unpause` can end manual pauses and the dispatch hold.
- **Hooks:** `provider_paused` and `provider_resumed`, see [extending](extending.md#hooks).

### Merge failures (`do_merge`)

`orch approve` records approval bound to the current branch tip and exits without a gate, merge or `preflight.shell_check`. The loop merges approved tickets and change epics in `_merge_pending_ready` at its next pass; a commit after approval voids it. `orch doctor` is the short-command exception and may run its checks. Merge failures in `do_merge` go through `gitops.route_merge_failure`, used by `merge_or_hold` and the loop. Failures have seven kinds:

| Kind | Trigger | Treatment |
|---|---|---|
| `children` | The ticket has open sub-tickets (checked first, before the worktree, base check and gate) | `ready-to-merge` kept; `needs-human` added; **no attempt counted** |
| `conflict` | The base is not an ancestor of the branch and merging it conflicts (`Merging <base> into <branch> conflicts in: <paths>. Merge it and resolve the conflicts.`) | Send-back: ticket back to `open` for rework, counted |
| `gate` | Merge gate fails or times out after the base check (`code` failure) | Send-back: ticket back to `open` for rework, counted |
| `env` | Merge gate fails after the base check (`env` failure); a merge branch is missing; `git commit-tree` fails (for example no git identity) | `ready-to-merge` kept; `needs-human` added |
| `checkout` | Uncommitted tracked changes in a working copy that has the merge target checked out, a failed fast-forward there, or the target checked out more than once | `ready-to-merge` kept; `needs-human` added |
| `moved` | The target moved again after the one return to the base check, the branch changed while the merge gate ran, or the integration branch could not be updated with the base (moved or dirty) | Wait (`MERGE_WAIT_KINDS`): `ready-to-merge` kept, no `needs-human`, no notification, logged `<tid>: merge waits (moved) — <why>`; retried by the loop |
| `change` | The ticket belongs to an integration change that is held (base conflict or blocked branch) | Wait (`MERGE_WAIT_KINDS`), as `moved`; retried by the loop once the hold is cleared |

The loop retries waiting merges in `_merge_pending_ready` for repos with `require_approval = false`, for tickets of a `"policy"` repo whose stored decision is not human, and for members of an integration change in any repo. A recorded human approval is consumed by this loop when its tip still matches. After the merge retries, `_summarize_waiting` runs `kinds.summarize` once for each unit whose `approval_summary` is `pending`, or is skipped for `no summary role configured` or for a paused provider while a `summary` role exists and a tool of it is not paused (`approval.summary_retry_due`, `kinds.summary_tool_free`; ADR-0024), that still has `ready-to-merge` and whose human decision is for the same tip. A failed summary is not retried. An unchanged paused skip writes nothing and sends no notification.

**Shared gate-failure hold.** If a change member's merge gate fails and another open member of
the same change names all failing test files in its `TEST:` or `Files:` line, orch adds a blocking
dependency on that fix ticket and keeps the failed member `ready-to-merge`. Its history records
`Held behind <fix>`. The merge pass skips units with open blockers and logs
`merge waits (blocked by …)` once per blocking set. Once the blocker closes, the regular merge
path runs again with a fresh merge gate; a later unmatched failure follows the ordinary
send-back path.

**The change epic.** For the change merge of an epic (see [Integration branches and the change merge](#integration-branches-and-the-change-merge)) the kinds are the same, but nothing is sent back: `moved` and `change` wait, and every other kind (also `gate`) holds the epic: it keeps `ready-to-merge` and gets `needs-human` with the reason, for a failed gate with the failing tests.

### Send-backs and the four bounds

A ticket is *sent back* when orch returns it to its implementer after its work was accepted once
or because the base moved under it (ADR-0018). There are four sources:

- a `conflict` or `gate` failure of `do_merge` for a ticket, not for a change epic
  (`reopen_after_merge_failure`, called through `route_merge_failure` by `merge_or_hold`, the loop
  and the loop): it also removes `ready-to-merge`, moves an `impl-*`
  role to `impl-complex`, reopens the ticket and notifies `Merge blocked`;
- a base conflict after the agent's run (step 3d of [A ticket's life](#a-tickets-life)):
  `Merging <base> into your branch conflicts after your run in: <paths>.`, no attempt counted;
- a base conflict before a review run (step 5): `Merging <base> into <branch> conflicts in:
  <paths>.`, the review ticket is closed as superseded and no review round is counted.

All of them go through one helper, `gitops.send_back`. It sets the ticket's findings to the reason
and appends `Sent back: <first 300 characters>` to its history, which the next prompt shows under
earlier failed attempts. While `st["sendbacks"]` is below `[general] max_sendbacks` (default 3) it
counts the send-back and records `st["sent_back"]`; at the limit it removes `ready-to-merge`, adds
`needs-human` with `send-back limit reached: <first line of the reason>` and sends nothing. With
the default, send-backs 1 to 3 happen and the fourth becomes `needs-human`. `needs_human` lives in
`gitops` so that `send_back` can call it; `kinds` re-exports it.

**No change after send-back.** `st["sent_back"]` holds the tree (`HEAD^{tree}`) and the base
commit at the time of the send-back (it is not written when either cannot be read). When the next
work attempt, after its commit, has the same tree and the base has not moved, the attempt fails as
`no change after send-back`: no gate, no gate reuse, no review. The record stays, so a second
unchanged run fails again and the attempts escalate as usual. When tree or base differ the record
is cleared and the run continues; a moved base is merged by the base check and gated, because it
can fix a failing merge gate.

**Empty branch after a passed attempt.** After the attempt gate passes, orch compares the
ticket branch tree with its target tree. If they are equal, it closes the work ticket with
`no change: already on <target>` (followed by the cleaned agent summary when present), removes
its worktree and branch, and emits `closed_unchanged`. It creates no review ticket and runs no
merge gate or merge. The existing no-change-after-send-back check takes precedence.

**Repeated questions.** Questions whose notification may be deferred are marked
`notify_deferred` in their question file. From the third human question since the last replan,
orch routes open human questions to a reachable replan role instead of notifying the human,
provided `replans < max_replans`; it records the question count at the replan. Otherwise the
deferred notification is sent once after the work run. `orch-agent ask` only records the
question and deferral; the loop performs routing.

**Question triage (ADR-0037).** A role of kind `work` with `question_triage = "<answer role>"` has its questions to the human answered by that answer role first. The order in `orch-agent ask` for such a ticket:

1. An identical open question (same `asked_for`, even after triage or escalation changed `answerer`) is a replay: it prints the existing question and stops.
2. A literal repeat on the same ticket, for any `--answerer`, is answered at once from the earlier answer. Texts match after NFKC, case folding, collapsed whitespace and removing trailing `?`, `.` and `!`. The earlier question must be answered by someone other than orch, and one answer is reused only once. The new question closes with `answered_by = "orch"` and `reused_from`, and `ask` prints the earlier answer and tells the agent to continue with it. A near repeat is left to the answer role, which sees the ticket's answered questions.
3. For a `--answerer human` question that is deferred for replan routing (the third since the last replan), the question stays with the human and keeps `triage_role`. If the ticket is routed to a replan, nothing is triaged. Otherwise `notify_deferred` hands the question to triage instead of notifying.
4. Otherwise a `--answerer human` question gets `role:<answer role>` instead of `answer:human`, `answerer = "opus"` and `triage_role`, and no notification goes out; questions for `opus` or `system` are unchanged.

The answer role answers or escalates as for any question. An escalation or a failed answer run makes it a human question again with the agent's reason (or answer) as `opus_note`, logs `triage escalated to the human` and notifies as usual. Answers given without the human send no notification. `orch status` lists them under `Answered without you:` while the blocked ticket is open, and `orch questions --triaged` lists all of them. An open triaged question shows `, asked for human` after its answerer on the `Waiting for an answer:` line of `orch status`; without `question_triage` nothing changes.

**Needs-human triage (ADR-0048).** A role of kind `work` with `question_triage` and `needs_human_triage = true` sends its limit stops to the same answer role before the human. When `escalate` would set `needs-human` because the role has no `escalate_to` or the replan limit is reached, after `too many failed attempts` (cause `attempts`) or `too many review rounds` (cause `review-rounds`), `kinds.triage_stop` creates a question instead: a question ticket with `role:<answer role>` that blocks the ticket, and a question file with `answerer = "opus"`, `asked_for = "human"`, `triage_role` and `stop = <cause>`. Its text is fixed (`orch would set needs-human on <t>: <why>. Is the cause a decision for the human, or a test or environment issue the implementer can fix with a hint?`), and its `context` is the ticket's `findings` (review rounds) or its last two history entries (attempts), as data, cut to 4000 characters. `q_format` adds `  Before needs-human: <cause> limit on <t>`. orch logs `<t>: <why>, triaged to <role> as <qid>` and sends no notification, sets no label and emits no `needs_human` event; the ticket keeps its role and counters and waits for the question. If creating the question fails, `needs-human` is set as before.

- **Answer:** recorded with `general = false`; the counter that was hit is reset (`attempts` or `review_rounds`), `findings` and `history` stay, and orch logs `<t>: triage answered the <cause> stop (<qid>), <counter> reset`. The ticket runs again with the answer under `## Answered questions`.
- **Escalation or failed answer run:** orch sets `needs-human` on the ticket with the reason `<why>; triage: <reason>`, then closes the question as answered by `orch` (`escalated to the human: <reason>`) and logs `<qid>: triage escalated to the human: <reason>`. The question is not handed to the human; the human gets the one `Ticket needs you` notification. A usage limit leaves the question with its role.
- **Bound:** one triage per ticket and cause. The question files are the record: when a question file with the same `db`, `blocks` and `stop` exists, answered or not, the next stop of that cause sets `needs-human` with the reason `<why> (after triage <qid>)`.
- Stop questions are not asked by the agent and do not count toward the third-question replan routing (`state.question_total` skips them). They appear in `Answered without you:`, `orch questions --triaged` and on the `Waiting for an answer:` line like any triaged question.

**The four bounds** keep every ticket from looping (ADR-0006 Decision 2, ADR-0018 Decision 5):

| Bound | Counts | Reset by `escalate` or a replan | At the limit |
|---|---|---|---|
| `max_attempts` | failed attempts (`fail`) | yes | escalation to `escalate_to`, else `needs-human` |
| `max_review_rounds` | `changes_requested` verdicts | yes | escalation to `escalate_to`, else `needs-human` |
| `max_replans` | completed replans | no | `needs-human` instead of another replan |
| `max_sendbacks` | send-backs | no | `needs-human` instead of another send-back |

### Human retry

For `env`, `checkout` and `children` merge faults, and for every held change merge, the ticket or epic stays `ready-to-merge` so no agent work is lost.  The dispatcher adds `needs-human` and sends a notification.  A human fixes the environment, commits or stashes the changes in the working copy that has the target checked out (or switches it to another branch), closes the open sub-tickets, or fixes the integration branch after a failed change merge gate, **removes `needs-human`**, and runs `orch approve <id>` to record approval again; `orch run` retries the merge.

A base conflict of an integration change is resolved differently: with `integration_conflict_role` an agent resolves it through a reviewed resolution ticket (see [Integration branches and the change merge](#integration-branches-and-the-change-merge)); otherwise, and after a fallback, the human merges the base branch into the integration branch by hand and commits there. orch clears the hold and `needs-human` on the epic by itself once the integration branch contains the base.

## Security model

See the [threat model](security/threat-model.md), [security requirements](security/security-requirements.md), [risk register](security/risk-register.md) and [data-flow diagrams](security/dfd.md). In short:
- **Trusted:** `orch.toml` and plugins (the operator's).
- **Layered configuration (ADR-0086):** a repo file's gate commands are configuration from the repo's reviewed base branch, not ticket text: orch reads it only with `git show` from the base tip, so an agent's edit counts after a human-approved merge, and a bad repo file is ignored as a whole. The ticket's `TEST:` line stays the single exception to "ticket text is never code". Trust classes decide which scope may set a key; team and repo files never set programs, argument lists, plugin files, approvals, branch moves or secrets, and the team file is a pinned local source (a commit id or a package version) that orch never fetches.
- **Machine settings (ADR-0045, ADR-0064):** the machine-local `machine.toml` (`ORCH_MACHINE_CONFIG`, `%APPDATA%\orch\machine.toml` or `~/.config/orch/machine.toml`) is operator configuration like `orch.toml`. Its `[schedule]`, `[profiles]` and `[host]` settings hold names, times, numbers and work kinds from fixed sets, no command, no path that is run and no prompt text; every value is checked by `schedule.load`, unknown keys in those tables are rejected, `nice` is 0–19 (only lowering), and `ORCH_GATE_WORKERS` is an integer orch formats itself and passes only in the gate environment, outside the reuse fingerprint. The optional `[host] name` is the operator's host label. Without it, orch records a prefixed SHA-256 hash of the machine id, or of the hostname when no machine id is available; it never records either raw value. Host and hardware readings use no subprocess. A hold delays work but never merges, approves or moves a branch. Since ADR-0086 the file is also the machine layer of the layered configuration: other keys the catalog allows at machine scope, including tool commands and `gate_shell`, are validated by `confkeys` and the layer loader like the same keys in `orch.toml` (they are operator configuration with the same trust), while unknown top-level tables are ignored and `orch doctor` warns about them. Every command that loads the configuration (`orch run`, `status`, `doctor`, `config show` and the others) reads the file through that shared loading; `orch-agent` never does.
- **Decision records (ADR-0074):** only registered, unchanged records reach the prompt as decisions: the id must be in the registry (state map `decisions`), the issue type must still be `decision`, and the SHA-256 of the current title and description must match the registered digest. orch registers a record after the ticket that reported it merges; a human registers records with `orch decisions import` or `orch decisions accept`, and takes them out of the prompt with `orch decisions retire`. Creating or editing a `decision` issue with `bd` registers nothing: a new issue stays out, and an edited registered record shows as `changed` and stays out.
- **Gate backends (ADR-0079):** a backend is plugin code with the trust of `[plugins]`. Its result is untrusted data: `read_result` reads only known keys with fixed bounds, and step names and test ids are display only. A remote result counts only for the submitted commit, no fallback is a pass, and orch never pushes (the only exception is the review branch of a repo with review requests, [ADR-0090](adr/0090-review-requests.md)). Changes to gate definition files are flagged by the `gate-definition` approval rule.
- **Flow graph (ADR-0080):** `orch flow show` is read-only: it reads only `orch.toml` through the loaded config, takes no instance lock, reads no state, calls no `bd`, starts no process and writes nothing; every renderer escapes configured names and passes labels through `flow.one_line` (REQ-407).
- **Instance graph (ADR-0085):** `orch graph` is read-only: it takes no instance lock, writes nothing, and calls only reading `bd` commands (the list of issues, and `bd show` with an id that passed the id check). It reads state without the lock and the run journal. Ticket text is untrusted data: every renderer escapes it per format and titles pass through `flow.one_line` (REQ-436, REQ-437).
- **Review requests (ADR-0090):** the git host is a trust boundary crossed only by `reviewreq.py` (HTTPS requests through `http_json`) and `gitops.push_review_branch` (the one `git push`: fast-forward only, a unit's own branch, never a tag, base or release branch, only after the published-base check). The provider token is a secret reference resolved at use, sent only in the `Authorization` header, never to git, never logged and dropped from child environments. Provider answers are untrusted data: numbers, object ids, logins and URLs are validated, and an approval counts only for the pushed tip, from a listed approver, with no listed approver requesting changes. A failure never approves.
- **Partly trusted:** prompts and role notes, which are reviewed in their repos.
- **Untrusted:** agent output, ticket text written by agents, memories, and everything agents read. The ticket's own notes field (`## Ticket notes` in the prompt) is ticket text like the description: data, never code or arguments.
- **Accepted risk and deployment assumption:** `attempt_check_command` is trusted operator configuration like `gate_setup`; the one exception to "ticket text is never code" is the ticket's gate command (ADR-0082): its metadata key `test`, else the first `TEST:` line of its description. It runs via the configured gate shell (`[general] gate_shell`, default `bash -lc`) in the ticket's worktree with the dispatcher's rights, and the dispatcher is assumed to run in a container or VM with only the workspace mounted. Workspace owners find both, plus "keep `[workspace] root` relative" and "local filesystem only", in the README section [Security assumptions](../README.md#security-assumptions).
- **Strategy matching (ADR-0015):** agent output is matched only by built-in strategies, on fixed positions with anchored patterns of observed messages (`claude-code`: the sole non-empty stdout line). Matched text is data only: it is never executed or used as an argument.
- **Codex tools (ADR-0016):** the template runs `codex exec --dangerously-bypass-approvals-and-sandbox`, so codex has no OS sandbox of its own and the same isolation as the Claude tools: the worktree, the scrubbed environment and the container or VM the dispatcher runs in.
- **Scrubbed agent environment (ADR-0007):** agents run without `ORCH_CONFIG`, `VIRTUAL_ENV`, `PYTHONHOME`, `PYTHONPATH`, the seven engine variables `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_CERT_PATH`, `DOCKER_TLS_VERIFY`, `CONTAINER_HOST`, `CONTAINER_CONNECTION` and `CONTAINER_SSHKEY`, and orch's scripts directory on `PATH`; they call back only through the `orch-agent` wrapper.
- **Container engine endpoint (ADR-0083):** the engine endpoint (`[containers] endpoint`, `tls_dir`) is a trust boundary that only `containers.py` crosses: it reaches the engine's child processes as arguments or `extra_env`, never orch's own environment, an agent's environment or a prompt. A same-uid agent can still run `podman` itself, so orch snapshots engine objects before each agent run and sweeps the new ones afterwards; a rootful local engine is refused without `allow_rootful` (R-180, R-181, R-182).
- **Per-run temp dirs (ADR-0042):** every gate run and every agent run (with its continuation run) gets its own 0700 directory below `[workspace] temp_root`, outside every worktree, as `TMPDIR`, `TEMP` and `TMP`; orch's gate files live in it. It is removed after the run without following links, and `orch run` sweeps what a killed run left at startup, reading only `temp_root`, so parallel orch processes of other workspaces (the test suite starts many) never touch each other's directories. Gate and agent code can still write anywhere the dispatcher's user can; the temp dir bounds where tools put their temporary data, it is not a sandbox.
- **Branches and checkouts (ADR-0019; the `release` step of the change or release pipeline, ADR-0026 and ADR-0103, is the one widening, below):** orch moves a base branch or an integration branch only by the merge commit of `gitops.merge_into` (a compare-and-swap `update-ref`, or a fast-forward of a clean checkout that has the target), never by a force update or a reset, and only targets that are the base branch or an integration branch orch created and recorded; `git branch -D` runs only on that recorded branch after its change merge. It never runs `git merge` in a checkout it does not own: the human's checkouts are read (`git worktree list`, `git status`) and written only by that clean fast-forward, and the base merge into an integration branch runs in an orch-owned temporary worktree. A conflict resolved by an agent (ADR-0038) travels on a ticket branch and reaches the integration branch only by the gated, reviewed member merge, so agent output still moves no shared branch otherwise. `auto_merge` runs `git merge` only in a detached, orch-owned, confined worktree (`_automerge-<name>`) and moves no ref; it passes only the integration branch's full ref and a commit id, never agent text, as arguments. Integration branch names come from the human-written change folder name, are checked with `git check-ref-format --branch`, may not start with `-`, are passed as full refs in argument lists, and never adopt a branch orch did not create. The narrow race in [Merging](#merging-without-a-working-copy) is accepted.
- **Approval policy (ADR-0024):** the decision (`approval.decide`) uses only ticket labels, `git diff --numstat` of `base...branch` and orch's own counters (review rounds, send-backs, flaky gates), never agent output or ticket text; rule strings are built from configuration values only. The built-in `loaded-file` rule (ADR-0047) makes changes to `[plugins] files` entries and files below `prompts_dir` inside the repo wait for a human; other files orch or the gate loads still need `paths`. Labels can be set by planners and removed by any agent with `bd`, so code that must always be seen belongs in `paths` (see the recommended list in [extending.md](extending.md#merge-approval-reposdb-require_approval-reposdbapproval)). A stored automatic decision is never trusted: it is recomputed, so a forged `state.json` can only make the outcome stricter. Policy labels that orch has seen on a ticket keep counting after a removal in Beads (`label:<name> (seen)`); only `orch approve` overrides them. The review summary is untrusted agent output: it comes from a read-only tool in a throwaway worktree, is cleaned of terminal escapes, cut at 4000 characters, labelled "agent-written, not used for the decision" and shown as text only. It never decides, never unblocks a merge and never counts as an attempt.
- **Run journal (ADR-0022):** `runs.jsonl` holds no prompt text, no agent output and no environment values, only metadata and a checked `status` word; transcripts are recorded by path and never opened or copied by orch. `orch logs` prints only a regular file whose resolved path is below the logs directory, with non-printable characters replaced. `orch metrics --csv` prefixes a cell starting with `=`, `+`, `-` or `@` with `'`. Plugin `transcript`/`usage` results are untrusted: `journal.clean_usage` keeps known keys with checked types, and a failing strategy method is logged and ignored.
- **Gate scopes and reports (ADR-0028):** the gate scope comes only from orch's change record and merge target, never from ticket text, labels or result fields, and an integration pass is never reused by a full gate. Changed path names come from agent-written trees: they reach the gate only as the bytes of the `ORCH_GATE_CHANGED` file, never as an argument or in the command string, and gate authors must read them NUL-separated, pass them after `--` and never `eval` them ([extending.md](extending.md#gate-variables-and-files)). A JUnit report is untrusted: it is read with fixed limits and known fields only, and it never changes a gate's result. The gate-debt ticket quotes test names only inside an escaped JSON block, so its description has no `TEST:` line. An agent can suppress the debt ticket with a lookalike open `gate-debt` ticket or close it (R-135, accepted); the check is advice, not a guard.
- **Doctor and completion (ADR-0023, ADR-0077):** `orch doctor` reads no ticket and writes nothing to Beads, git or orch's state. Its probes (`bd version`, `bd list --limit 1`, the strategies' version and login probes) use fixed argument lists, and their output is data: it is parsed with anchored patterns, cleaned of non-printable characters and never executed or used as an argument. `--gate` runs its probe through the gate path (`gitops.probe_gate`, with `gate_setup` and the gate shell), and `--live` is refused inside an agent run, like `--gate`. Plugin checks run only in `orch doctor`, must be read-only and must bound their own run time (R-83, accepted). Shell completion uses argcomplete from the optional `beads-orch[completion]` extra, imported lazily in `cli.py`. Completers provide commands and options, paths only for path arguments, and values such as tickets, questions, repositories and other names; ticket candidates are bounded to 20 and zsh and fish display cleaned titles. Bash, zsh and fish loaders are shipped in the wheel and run the `orch` found on `$PATH`; they do nothing when sourced. Ticket completion uses one cache file per kind.
- **Candidate ranking (ADR-0025):** candidate titles, descriptions, notes, link titles and close reasons are untrusted. They reach the ranker only as one JSON document (control characters and backticks escaped, fields cut) under a heading that calls them data, to a read-only tool in the snapshot, so the role must not have `bd` or write access (REQ-138). The result files are data: the final step reads only `batches` and `housekeeping`, the bug step (`ranker-bugs.md`, ADR-0109) only `fold`, `bug_batches`, `triage` and `overlaps`, every id is checked against the input's open candidates and read again live before a write, names, sizes, types and part titles follow fixed rules, and reasons are cleaned and cut. No agent text becomes a command, an option or a label other than `batch:<name>` with a checked name, and free-text arguments of `bd` start with fixed orch text. Beads writes happen only at the autonomy levels of the table in [extending.md](extending.md#autonomy-levels), only on open candidates, and never add a `role:` label, so a ranking creates nothing that orch dispatches. `rank`, `accept` and `pin` are refused inside an agent run (REQ-136 to REQ-148 cover the input, the validation, the levels, the commands and the triggers). Residual: a ranker can rank or group misleadingly; a human reads the table before `accept`, and level 2 writes only labels and `related` links.
- **Change pipeline (ADR-0026):**
  - **Commands are operator code.** `command:<name>`, `version_command`, `validate_command` and towncrier run through the gate shell with `gate_setup`, in orch's own environment and with the dispatcher's rights, like the gate; this is the same accepted risk and deployment assumption as the `TEST:` line above. The command strings come only from `orch.toml`, placeholders are plain names checked at load, and their values come only from orch's own data (version, tag, change folder name, repo path) and pass fixed character rules (no space, quote, `$`, backtick or shell operator); no ticket, candidate, proposal or agent text is ever a value. The rendered command is journalled, so secrets go into environment variables, never into `orch.toml` ([extending.md](extending.md#placeholders)); hold tickets mask URL credentials and secret-looking environment values in the output tail as a safety net.
  - **Git.** The `release` step is the one widening of the branch rule above: it moves the configured release branch only by `merge_into` behind its own guard `release_movable` (`movable` and `do_merge` are unchanged), merges the release branch back into the base branch (only the release commit, checked by ancestry first), and creates a new annotated tag `v<version>` after an absence check; never `-f`, never a moved or deleted tag, no `git merge`, no push anywhere. The release commit may change only the changelog. Command steps run in throwaway clones without a remote, which share no `refs/heads` with the repo.
  - **Untrusted input to the proposer.** Candidate text reaches the `propose` agent only as one JSON document (control characters and backticks escaped, fields cut) under a heading that calls it data, below orch's own `TEST:` line, which no JSON line can imitate. The proposal is untrusted output: files on a branch, checked by the validate gate, a review, the merge gate and, with `approve-proposal`, a forced `orch approve`. Which candidates a change closes comes from orch's state, or from a fixed-pattern `Candidates:` line whose ids are checked live as open candidates; free text is never scanned.
  - **The release-after-merge flag (ADR-0103).** The metadata `release_after_merge` is set only by `orch release after` (refused in an agent run, like every `orch release` write) and only the string `true` and the JSON boolean `true` (how real bd stores a bare `true`) count; every other value is false. It selects whether a trigger is written; it never becomes an argument, a path or a command. A trigger in a repo without a release table is dropped with a log line.
  - **Restart.** `restart-self` re-executes the same interpreter with the same arguments; nothing from state, tickets or configuration enters `argv`. It runs only when no job runs, and an installation change before any step other than `restart-self` stops the loop.
  - **Agents cannot drive it.** The writing `orch pipeline` actions are refused inside an agent run, and a `ready-to-merge` label set by an agent cannot shorten `approve-proposal`.
- **Secrets (ADR-0035):** `[notify] ntfy_url` and `ntfy_token` may be references (`{ secret = "ntfy-url" }`) that resolve at each use, from the environment first, then the system keyring (optional extra `beads-orch[keyring]`); orch caches no value and never prints or journals one, and `orch secret` has no command that shows a value. `ORCH_SECRET_*` names and the `env` names of references are removed from the environment of every child process (agents, the gate, `gate_setup`, `TEST:` lines, `command:` steps, `bd`, `git`). Set `ORCH_SECRET_*` and the referenced `env` variables only in the environment of the orch process (a service unit, an env file, `VAR=… orch run`), never in shell startup files (`~/.profile`, `~/.bashrc`), because the gate's login shell (`bash -lc`) and agents' own shells re-read them and undo the drop. The keyring and orch's environment are readable by every process of the dispatcher's user, agents included, so the dispatcher's user (in its container or VM) should have a keyring with orch's secrets only; the keyring is per user, not per workspace or process.
- **Parallel dispatch (ADR-0046):** the scheduler, the workers, the pool and its locks run in the one `orch run` process and its trust zone; threads add no trust boundary. The limits `max_parallel`, `max_gates`, `memory_reserve_mb`, `cpu_target`, `gate_cpu_target` (machine settings) and `[tools.<name>] max_parallel` (`orch.toml`) are checked integers with ranges; raising them gains no code execution, path or privilege, only more parallel work of tickets that would run anyway (an agent editing them outside its confinement is R-175, Accepted (band)). The resource fields `peak_rss_mb` and `cpu_s` and the admission readings are measured by orch itself from `/proc`, `os.wait4`, `os.getloadavg` and `os.cpu_count` and rounded to numbers; they are never taken from agent output, and no result-file field, ticket text or agent log line reaches admission. The new readings start no subprocess. Branches still move only through `merge_into`: the per-`(repo, branch)` lock only orders orch's own threads, and the compare-and-swap, the approval and the merge gate still come first. Waiting reasons in `<data>/pool.json` are formatted by orch, and `orch status` prints every Jobs-block field through `flow.one_line`. A job may read a configuration that is reloaded mid-run (accepted, see [The scheduler and the worker pool](#the-scheduler-and-the-worker-pool)).
- **Refusal guard (ADR-0007):** inside an agent run, the dispatcher commands `run`, `plan`, `approve`, `answer`, `notify` and `secret` (every action), and the writing actions of `orch candidates` and `orch pipeline`, refuse to act when the resolved config path is the run's own `orch.toml`.

**Agent tools as `.cmd`/`.bat` shims (Windows):** When an agent tool's `cmd[0]` resolves via
`shutil.which` to a `.cmd` or `.bat` file, the untrusted prompt text reaches the shim through
cmd.exe batch-argument rules, enabling argument injection. `preflight.check` logs a warning when
this is detected (not a failure); the recommended mitigation is to configure a native executable
instead. Residual protection: Python 3.11.9+/3.12.3+ rejects unsafe arguments to batch files
(`subprocess` raises `ValueError`). See R-3 in
[security/risk-register.md](security/risk-register.md).
