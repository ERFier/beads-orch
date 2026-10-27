# Design

## Context

Code facts the decisions rely on (`src/beads_orch/loop.py`, `pool.py`, `pipeline.py`, `gitops.py`; ADR-0046, ADR-0050):

- **Keys.** `Pool.start(kind, keys, fn)` starts a job only when no running job owns any of its keys and a slot is free. The keys stay owned until the job ends. Keys are `ticket:<db>:<id>`, `target:<db>:<branch>`, `pipeline:<db>` and `summary`.
- **The merge queue.** Each pass, `loop.run` offers one `merge` job per `(db, ticket_base)` group of ready-to-merge rows. Its keys are `target:<db>:<target>` and the ticket keys of its rows. `_run_merge_job` runs `_merge_queue`, whose `do_merge` calls `ensure_base`, the merge gate and `merge_into` while the job holds the target key. Merges into one target therefore run one after another.
- **Order of a pass:** merge jobs, summary, pipeline jobs (one per repo, key `pipeline:<db>`), tickets. With `max_parallel = 1`, `offer` drains after every start, so only one job runs at a time.
- **One pipeline tick runs one step.** `pipeline.tick_repo` → `_step_once` runs the current step once and saves the entry. `release` (`_release_steps`) runs, resumably (ADR-0026 Decision 6): step 1 the version; step 2 the release gate, towncrier and the release commit on `<chore>/release-<version>` (orch's own branch, in its own worktree); step 3 `merge_into(branch, release_branch)`; step 4 the tag; step 5 `_release_back`, which merges `release_branch` into the base, after merging a moved base into the release branch (ADR-0050). Steps 3 and 5 move shared branches. Only step 2 runs a gate. Steps 3–5 are git operations.
- **`merge_into`** moves a target only by a compare-and-swap of the merge commit. A unit whose target moved after its `ensure_base` gets kind `moved`. `do_merge` then goes back to `ensure_base` once, which means a second merge gate.
- **Integration branches.** `ticket_worktree` (from `run_ticket` in `kinds.py` and `process_archive` in `archive.py`, both inside ticket jobs) calls `sync_integration` before it creates a member's worktree. `sync_integration` merges the base into the integration branch and moves it by compare-and-swap under `_branch_lock`. Member merge jobs hold `target:<db>:<integration branch>`, and their `do_merge` also calls `sync_integration` first. `_merge_change` (a change epic's merge job, key `target:<db>:<base>`) syncs the integration branch too. It runs only after every member is closed (`open_descendants`) and no resolution ticket is open, so no member merge job into that branch can run then.
- **Interrupts.** A pipeline step gets `ctx.stopping()`, true once a stop was requested. The first interrupt lets running jobs end (no new offers). The second stops all jobs.

Goals: no orch job moves a shared branch while a merge job into that branch runs; the merge queue keeps its order and nothing changes with `max_parallel = 1`; ticket merges are not blocked during the release gate.

Non-goals: FIFO across queues, speculative batching, a gate on the merge back, hand merges, several orch processes.

### Requirement numbers

ADR-0044 Decision 5: functional rules go to OpenSpec specs. The ADDED requirement gets one new id, class `spec`, capability `parallel-dispatch`. The MODIFIED requirement keeps REQ-105. At the time of writing `orch-agent ids REQ- --count 1` fails in this repo (`no REQ- ids of 6 digits left`, filed as `beads-orch-ql92`), so this change names no number. Task 1.1 reserves it with that command.

| ID | Requirement | Capability |
|---|---|---|
| REQ-`<n>` (new) | A job claims a target before it moves it | parallel-dispatch |
| REQ-105 (modified) | The integration branch follows the base branch | change-integration |

The decision record is ADR-0052 (reserved with `orch-agent ids ADR-`).

## Decisions

### 1. A claim of keys from inside a job

`Pool` gains `claim(keys, *, wait, stopping, on_wait=None)`, a context manager that yields `True` with the keys owned, or `False`:

- When no job owns any of the keys, the claim adds them to the owned set and yields `True`. At the end of the `with` block it removes them and notifies the pool's condition, as a job end does.
- With `wait=False` and an owned key, it yields `False` at once.
- With `wait=True` and an owned key, it records the keys as *wanted* and waits on the pool's condition, at most 0.25 s per wait (as `loop.SLICE_S`), until all keys are free (then as above) or `stopping()` is true (then it yields `False`). Before the first wait it calls `on_wait(busy)` once, outside the condition, with the keys another job owns, so the caller can log the wait. `Pool.start` refuses a job whose keys meet a wanted key, so a merge job offered in a later pass cannot take the key first. The wanted keys are removed when the claim ends, in every case.
- A module-level `pool.claim(keys, *, wait, stopping, on_wait)` uses the pool `loop.run` installs next to the admission (`pool.install`, `pool.uninstall`). Without an installed pool it yields `True` without owning anything. The serial `pipeline.tick` and the tests that call steps directly keep today's behaviour.

Claims are not recorded in `runs` or `pool.json`: they live inside a job, which is recorded already, and end with it.

No deadlock: a merge job never claims. The release claims all its keys at once, so it never holds one key while it waits for another. A dispatch claim never waits.

Rejected:
- **Compute the keys when the pipeline job is offered** (the target keys whenever the current step is `release`). The job would hold the base key through the release gate. ADR-0050 Decision 1 rejected blocking every approved ticket merge for that time.
- **A claim that fails at once and lets the step return `wait`.** Merge jobs are offered before pipeline jobs in every pass, and one for a waiting row runs on every pass. The release could then wait as long as merges keep coming. The wanted keys are the smallest guard against that, and the waiting job holds only its slot.
- **Run the merge back as an entry of the base's merge queue, with a merge gate** (the candidate's second option). ADR-0050 Decision 1 rejected a full gate on the merge back. The claim already keeps orch's own merges out of steps 3–5.
- **Move the release moves into the scheduler thread.** ADR-0046 rejected merges and pipeline work in the scheduler.

### 2. The release step claims `release_branch` and the base for steps 3–5

In `_release_steps`, after the version and the release commit are recorded (steps 1–2), and before whichever of steps 3–5 remain, the step enters `pool.claim({target_key(db, rb), target_key(db, base)}, wait=True, stopping=ctx.stopping)` and runs the remaining steps inside it.

- Before it waits, it logs `pipeline <db>: release waits for the merge queue of <branch>` once from `on_wait`, naming the first busy branch (base before `release_branch`).
- When the claim yields `False` (a stop was requested), the step returns `Outcome("wait", "release waits for the merge queue of <branch>")`. The entry keeps its recorded `release` fields, and the next run resumes at the same step (ADR-0026 Decision 6).
- Steps 1–2 (version, release gate, towncrier, release commit) run without a claim. They move only orch's own release branch.
- `merge_into`'s compare-and-swap and ADR-0050's merge of a moved base stay unchanged. They cover hand merges and tickets merged between the change merge and the release.

Rejected:
- **Claim the base for the whole release step.** It would block merges during the release gate (see Decision 1).
- **Claim `release_branch` for step 3 and the base for step 5 separately.** The steps take seconds together, and two claims in turn would leave a window for a merge into the base between the tag and the merge back. That window costs a base merge into the release branch, not a hold, but one claim is simpler.
- **Make every pipeline step claim keys.** No other built-in step moves a shared branch: `propose` and `plan` create branches and tickets, and `command:` runs operator commands.

### 3. The base sync at dispatch skips a busy integration branch

In `ticket_worktree`, before `sync_integration`, the job enters `pool.claim({target_key(db, integration_branch)}, wait=False)`:

- `True`: the sync runs inside the claim, as today (a conflict or `retry` still returns `None`).
- `False`: a member merge job into that integration branch runs. `ticket_worktree` skips the sync, logs `<tid>: <branch> is merging; base merge left to its merges` and creates the worktree from the integration branch as it is.

The next sync brings the base in. That is the member merge (whose `do_merge` syncs first under its target key) or the next dispatch. A base conflict is then found at that sync and holds the change as today (REQ-105, ADR-0038).

`_merge_change` and the member merge need no claim. `_merge_change` runs only when no member is open, and a member merge already holds the key.

Rejected:
- **Wait for the claim at dispatch.** The ticket job would hold a pool slot for up to one merge gate before its agent starts.
- **Return `None` (the ticket stays open) while the branch is busy.** The loop would see a run that changed nothing and skip the ticket until idle.
- **Hold the integration branch's key for the whole ticket job.** ADR-0046 rejected owning the integration branch per ticket job; it would block merges into the branch for a whole agent run.

### 4. Compatibility

No `orch.toml`, `machine.toml`, `state.json`, result-file or journal change. A state entry held at `release` by an older orch resumes as before. With `max_parallel = 1`, every claim succeeds at once because no other job runs, so the order and the log of the serial loop are unchanged. No hook event, kind, label, CLI command, module or dependency is added. `tests/fakes/` does not change.

## Invariants

- **No push, tags only created:** unchanged.
- **Branch moves only through `merge_into`'s compare-and-swap** (and ADR-0050's moves of orch's own release branch): unchanged. The claim only waits before moves orch already makes.
- **No `git merge` in a checkout orch does not own:** unchanged; no new merge.
- **Hooks never stop the loop:** not touched.
- **Merges into one target in order (REQ-264):** kept. A wanted key only delays the next merge job into that target until the release's steps 3–5 end.

## Risks / Trade-offs

- **A waiting release holds a pool slot.** At `max_parallel = 2`, a release waiting behind a merge gate leaves no slot for a ticket until that gate ends. The wait is at most one merge job, and it happens once per change.
- **Merges into the base wait for steps 3–5.** These are git operations, without a gate.
- **A ticket may start on an integration branch without the newest base.** Its merge syncs first, so nothing untested is merged; a base conflict is found one sync later.
- **The saving is not measured.** With `max_parallel = 1` there were 0 lost races in 579 merges. The follow-up counts `merge waits (moved)`, the release waits and the skipped syncs during the first weeks at `max_parallel = 2`.

## Security

- No new input reaches a command or argument. Keys are built from configured repo and branch names, as today.
- The new log lines name a configured branch and a ticket id, cleaned as other log lines are.
- A claim cannot stop the loop. It waits on the pool's condition only while another job owns the key, and it ends on a stop request.
- The threat-model rows of parallel dispatch get one sentence: a pipeline step that moves a shared branch claims its target, so orch's moves of one branch are serialised in process. `merge_into`'s compare-and-swap still guards moves by other processes.
