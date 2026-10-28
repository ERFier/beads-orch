# ADR-0052: Merge queue — a job claims a target before it moves it

Status: Accepted · Date: 2026-10-27 · Candidate `beads-orch-wx05` · Spec `openspec/changes/merge-queue` · Amends ADR-0046 (a job claims target keys from inside, wanted keys refused by `Pool.start`; the base sync at dispatch skips a busy integration branch) and ADR-0050 (steps 3–5 of `release` run under the claim; the rejected "hold ticket merges into the base while the release runs" is narrowed to steps 3–5) · Builds on ADR-0019 and ADR-0026 (Decision 6)

## Context

- **orch already queues its own merges per target, except two moves.** Since parallel dispatch (ADR-0046), `loop._merge_queues` groups the ready-to-merge units by `(repo, ticket_base)`. Each group runs as one pool job that holds `pool.target_key(db, target)` for the whole `ensure_base` + merge gate + `merge_into`, so ticket merges and change merges into one target do not race each other. Two moves of a shared branch run without that key:
  - **The release step** (`pipeline._release_steps`, pool key `pipeline:<db>` only) merges the release commit into `release_branch` (step 3) and the release branch back into the base (step 5). A merge job into the base can run its merge gate at the same time. When the merge back moves the base first, that merge loses the compare-and-swap (`target moved`), merges the base again and re-runs its full merge gate (about 540 s off-hours, 930–990 s in the office profile, from the candidate). When the ticket merge moves the base first, step 5 merges the base into the release branch without a gate (ADR-0050 Decision 1, behind the changelog diff guard) and waits (`<base> moved during the merge back; merging again`).
  - **The base sync at dispatch** (`gitops.ticket_worktree` → `sync_integration`, called from a ticket job that holds only `ticket:<db>:<id>`) moves a change's integration branch. A member merge job into that integration branch that already ran `ensure_base` and its gate then loses its compare-and-swap in the same way and re-runs its gate.
- **Observed so far.** The release hold `beads-orch-72fq` on 2026-10-27 (candidate `beads-orch-gjf0`) came from a ticket merged between the change merge and the release; ADR-0050 fixed that hold. `/workspaces/orch-console.log` has 0 `merge waits (moved)` lines in 579 merges up to 2026-10-27, because `max_parallel = 1` runs one job at a time. The race needs `max_parallel ≥ 2`, which the parallel-dispatch rollout sets from about 2026-10-28.
- **The saving is not measured.** How many lost merges and re-run gates this removes is a hypothesis until the first weeks at `max_parallel = 2` are counted (see Migration). The decisions below therefore only order moves that would race; with `max_parallel = 1` they keep the current behaviour.

This ADR takes the candidate `beads-orch-wx05`.

Code facts the decisions rely on (`src/beads_orch/loop.py`, `pool.py`, `pipeline.py`, `gitops.py`; ADR-0046, ADR-0050):

- **Keys.** `Pool.start(kind, keys, fn)` starts a job only when no running job owns any of its keys and a slot is free. The keys stay owned until the job ends. Keys are `ticket:<db>:<id>`, `target:<db>:<branch>`, `pipeline:<db>` and `summary`.
- **The merge queue.** Each pass, `loop.run` offers one `merge` job per `(db, ticket_base)` group of ready-to-merge rows. Its keys are `target:<db>:<target>` and the ticket keys of its rows. `_run_merge_job` runs `_merge_queue`, whose `do_merge` calls `ensure_base`, the merge gate and `merge_into` while the job holds the target key. Merges into one target therefore run one after another (REQ-264).
- **Order of a pass:** merge jobs, summary, pipeline jobs (one per repo, key `pipeline:<db>`), tickets. With `max_parallel = 1`, `offer` drains after every start, so only one job runs at a time.
- **One pipeline tick runs one step.** `pipeline.tick_repo` → `_step_once` runs the current step once and saves the entry. `release` (`_release_steps`) runs resumably (ADR-0026 Decision 6): step 1 the version; step 2 the release gate, towncrier and the release commit on `<chore>/release-<version>` (orch's own branch, in its own worktree); step 3 `merge_into(branch, release_branch)`; step 4 the tag; step 5 `_release_back`, which merges `release_branch` into the base, after merging a moved base into the release branch (ADR-0050). Steps 3 and 5 move shared branches. Only step 2 runs a gate; steps 3–5 are git operations.
- **`merge_into`** moves a target only by a compare-and-swap of the merge commit. A unit whose target moved after its `ensure_base` gets kind `moved`; `do_merge` then goes back to `ensure_base` once, which means a second merge gate.
- **Integration branches.** `ticket_worktree` (from `run_ticket` in `kinds.py` and `process_archive` in `archive.py`, both inside ticket jobs) calls `sync_integration` before it creates a member's worktree. `sync_integration` merges the base into the integration branch and moves it by compare-and-swap under `_branch_lock`. Member merge jobs hold `target:<db>:<integration branch>`, and their `do_merge` also calls `sync_integration` first. `_merge_change` (a change epic's merge job, key `target:<db>:<base>`) syncs the integration branch too; it runs only after every member is closed (`open_descendants`) and no resolution ticket is open, so no member merge job into that branch can run then.
- **Interrupts.** A pipeline step gets `ctx.stopping()`, true once a stop was requested. The first interrupt lets running jobs end (no new offers); the second stops all jobs.

Goals: no orch job moves a shared branch while a merge job into that branch runs; the merge queue keeps its order and nothing changes with `max_parallel = 1`; ticket merges are not blocked during the release gate.

Non-goals: FIFO order and starvation guards across merge queues, speculative batching (Zuul/bors style); a gate on the merge back (ADR-0050 rejected it); hand merges outside orch (the compare-and-swap still catches them); plugin step kinds that move branches (the claim is internal to `pool.py`, not an extension point); several orch processes per workspace (`beads-orch-1t6`, `beads-orch-4bz`; keys stay in-process).

### Requirement numbers

ADR-0044 Decision 5: functional rules go to OpenSpec specs. The ADDED requirement of `openspec/changes/merge-queue/specs/parallel-dispatch/spec.md` gets one new id, class `spec` in the threat model's Requirement index; the MODIFIED requirement of `specs/change-integration/spec.md` keeps REQ-105 and its index line. Tests of the new requirement are named `test_req292_…`.

REQ-292 was assigned by hand: the reservation `orch-agent ids REQ- --count 1` failed on 2026-10-27 (`ids: no REQ- ids of 6 digits left in beads-orch`, because the example ids REQ-999999 and others in ADR-0051 and the threat model are counted; backlog bug `beads-orch-ql92`). The human answered (`beads-orch-y31a.6`) with REQ-292, the next id after the highest real one, REQ-291, on every `refs/heads/*`. Later tickets read it from here.

| ID | Requirement | Capability |
|---|---|---|
| REQ-292 (new) | A job claims a target before it moves it | `parallel-dispatch` |
| REQ-105 (modified) | The integration branch follows the base branch | `change-integration` |

## Decision

### 1. A claim of keys from inside a job (REQ-292)

`Pool` gains `claim(keys, *, wait, stopping, on_wait=None)`, a context manager that yields `True` with the keys owned, or `False`:

- When no job or claim owns any of the keys, the claim adds them to the owned set and yields `True`. At the end of the `with` block it removes them and notifies the pool's condition, as a job end does.
- With `wait=False` and an owned key, it yields `False` at once and owns nothing.
- With `wait=True` and an owned key, it records the keys as **wanted** and waits on the pool's condition in slices of at most 0.25 s (`loop.SLICE_S`), until all keys are free (then as above) or `stopping()` is true (then it yields `False`). Before the first wait it calls `on_wait(busy)` once, outside the pool's condition, with the keys another job owns, so the caller can log the wait. `Pool.start` refuses a job whose keys meet a wanted key, so a merge job offered in a later pass cannot take the key first.
- The owned and the wanted keys of the claim are removed when the claim ends, in every case (normal end, `False`, an exception in the block), with a notify of the condition.
- Module-level `install_pool(p)`, `uninstall_pool()` and `claim(keys, *, wait, stopping=lambda: False, on_wait=None)` use the pool `loop.run` installs next to the admission (`pool.install`) and removes in the same `finally` (`pool.uninstall`). Without an installed pool, `claim` yields `True` without owning anything, so the serial `pipeline.tick` and the tests that call steps directly keep today's behaviour.

Claims are not recorded in `runs` or `<data>/pool.json`: they live inside a job, which is recorded already, and end with it.

No deadlock: a merge job never claims; the release claims all its keys at once, so it never holds one key while it waits for another; a dispatch claim never waits.

Rejected:

- **Compute the keys when the pipeline job is offered** (the target keys whenever the current step is `release`). The job would hold the base key through the release gate; ADR-0050 Decision 1 rejected blocking every approved ticket merge for that time.
- **A claim that fails at once and lets the step return `wait`.** Merge jobs are offered before pipeline jobs in every pass, and one for a waiting row runs on every pass, so the release could wait as long as merges keep coming. The wanted keys are the smallest guard against that, and the waiting job holds only its slot.
- **Run the merge back as an entry of the base's merge queue, with a merge gate** (the candidate's second option). ADR-0050 Decision 1 rejected a full gate on the merge back; the claim already keeps orch's own merges out of steps 3–5.
- **Move the release moves into the scheduler thread.** ADR-0046 rejected merges and pipeline work in the scheduler.

### 2. The release step claims `release_branch` and the base for steps 3–5 (REQ-292)

In `_release_steps`, after the version and the release commit are recorded (steps 1–2) and before whichever of steps 3–5 remain, the step enters `pool.claim({target_key(db, release_branch), target_key(db, base)}, wait=True, stopping=ctx.stopping)` and runs the remaining steps inside it.

- Before it waits, `on_wait` logs `pipeline <db>: release waits for the merge queue of <branch>` once, naming the first busy branch, the base before `release_branch`.
- When the claim yields `False` (a stop was requested), the step returns `Outcome("wait", "release waits for the merge queue of <branch>")`. The entry keeps its recorded `release` fields, and the next run resumes at the same step from the recorded release state (ADR-0026 Decision 6).
- Steps 1–2 (version, release gate, towncrier, release commit) run without a claim. They move only orch's own release branch.
- `merge_into`'s compare-and-swap and ADR-0050's merge of a moved base into the release branch stay unchanged. They cover hand merges and tickets merged between the change merge and the release.

This amends ADR-0050: its rejected alternative "hold ticket merges into the base while the release runs" stays rejected for the whole release step and its predecessors, but is narrowed for steps 3–5, which now hold the base's key (as a claim) for the seconds of their git operations. ADR-0050's body stays as written.

Rejected:

- **Claim the base for the whole release step.** It would block merges during the release gate (see Decision 1).
- **Claim `release_branch` for step 3 and the base for step 5 separately.** The steps take seconds together, and two claims in turn would leave a window for a merge into the base between the tag and the merge back. That window costs a base merge into the release branch, not a hold, but one claim is simpler.
- **Make every pipeline step claim keys.** No other built-in step moves a shared branch: `propose` and `plan` create branches and tickets, and `command:` runs operator commands.

### 3. The base sync at dispatch skips a busy integration branch (REQ-105, modified)

In `ticket_worktree`, before `sync_integration`, the job enters `pool.claim({target_key(db, integration_branch)}, wait=False)`:

- `True`: the sync runs inside the claim, as today (a conflict or `retry` still returns `None`).
- `False`: a member merge job into that integration branch runs. `ticket_worktree` skips the sync, logs `<tid>: <branch> is merging; base merge left to its merges` and creates the worktree from the integration branch as it is.

The next sync brings the base in: the member merge (whose `do_merge` syncs first under its target key) or the next dispatch. A base conflict is then found at that sync and holds the change as today (REQ-105, ADR-0038).

`_merge_change` and the member merge need no claim: `_merge_change` runs only when no member is open, and a member merge already holds the key.

This amends ADR-0046: a ticket job may now own an integration branch's target key, as a claim, for the duration of its base sync.

Rejected:

- **Wait for the claim at dispatch.** The ticket job would hold a pool slot for up to one merge gate before its agent starts.
- **Return `None` (the ticket stays open) while the branch is busy.** The loop would see a run that changed nothing and skip the ticket until idle.
- **Hold the integration branch's key for the whole ticket job.** ADR-0046 rejected owning the integration branch per ticket job; it would block merges into the branch for a whole agent run.

### 4. Compatibility

No `orch.toml`, `machine.toml`, `state.json`, result-file or journal change. A state entry held at `release` by an older orch resumes as before. With `max_parallel = 1`, every claim succeeds at once because no other job runs, so the order and the log of the serial loop are unchanged. No hook event, kind, label, CLI command, module or dependency is added. `tests/fakes/` does not change.

## Invariants

- **No push, tags only created:** unchanged; no tag is moved.
- **Branch moves only through `merge_into`'s compare-and-swap** (and ADR-0050's moves of orch's own release branch): unchanged. The claim only waits before moves orch already makes.
- **No `git merge` in a checkout orch does not own:** unchanged; no new `git merge`.
- **Hooks never stop the loop:** not touched.
- **Merges into one target in order (REQ-264):** kept. A wanted key only delays the next merge job into that target until the release's steps 3–5 end.

## Consequences and risks

| Risk | Treatment |
|---|---|
| **A waiting release holds a pool slot.** At `max_parallel = 2`, a release waiting behind a merge gate leaves no slot for a ticket until that gate ends. | The wait is at most one merge job (the wanted keys stop later ones), and it happens once per change. |
| **Merges into the base wait for steps 3–5.** | These are git operations without a gate; they take seconds. |
| **A ticket may start on an integration branch without the newest base.** | Its merge syncs first, so nothing untested is merged; a base conflict is found one sync later and holds as today. |
| **The saving is not measured.** With `max_parallel = 1` there were 0 lost races in 579 merges. | The Workflow follow-up counts `merge waits (moved)`, the release waits and the skipped syncs during the first weeks at `max_parallel = 2` (see Migration). |
| **A claim that never ends would block its keys.** | A claim lives only inside a `with` block of a running job; owned and wanted keys are removed in every case, and a waiting claim ends on `stopping()`. |

Security (the threat-model assessment is the next ticket of this change, owned by the security architect; this ADR adds only the `spec` index line of REQ-292 and one sentence to the PD3 mitigation, and derives no `security` REQ, ADR-0044 Decision 5):

- No new input reaches a command or argument. Keys are built from configured repo and branch names, as today.
- The new log lines name a configured branch and a ticket id, cleaned as other log lines are.
- A claim cannot stop the loop. It waits on the pool's condition only while another job owns the key, and it ends on a stop request.
- PD3 gains: a pipeline step that moves a shared branch claims its target key, so orch's own moves of one branch are serialised in process, while `merge_into`'s compare-and-swap guards moves by other processes.

Other consequences:

- Contract surface: new log lines `pipeline <db>: release waits for the merge queue of <branch>` and `<tid>: <branch> is merging; base merge left to its merges`; the `release` step may return `wait` with `release waits for the merge queue of <branch>` after a stop.
- **No** new `orch.toml` key, `machine.toml` key, `state.json` field, result-file field, journal field, hook event, kind, label, prompt placeholder, CLI command, module or dependency. No push, no tag moved, no new `git merge`.
- Not BREAKING for `orch.toml`, `state.json`, result files or the journal.
- `tests/fakes/` (fake `bd`, fake agent) is unchanged; no new e2e test: the claim is a pool primitive (unit), and its uses are one release step or one dispatch over temporary repos with the fake gate and the fake `bd` (integration).
- One `fixed` changelog fragment for the change (`changelog.d/+merge-queue.fixed.md`).
- This ADR amends ADR-0046 (claims from inside a job, wanted keys refused by `Pool.start`, the skipped dispatch sync) and ADR-0050 (steps 3–5 under the claim; its rejected hold narrowed to steps 3–5). Their bodies stay as written.

## Implementation guidance

### `src/beads_orch/pool.py` (Decision 1)

```python
class Pool:
    _wanted: set[str]  # keys of waiting claims; Pool.start refuses jobs that meet them

    @contextmanager
    def claim(
        self,
        keys: Iterable[str],
        *,
        wait: bool,
        stopping: Callable[[], bool],
        on_wait: Callable[[set[str]], None] | None = None,
    ) -> Iterator[bool]:
        """Own `keys` for the block (True) or yield False: busy without wait, or stopping()."""


def install_pool(p: Pool) -> None: ...
def uninstall_pool() -> None: ...


@contextmanager
def claim(
    keys: Iterable[str],
    *,
    wait: bool,
    stopping: Callable[[], bool] = lambda: False,
    on_wait: Callable[[set[str]], None] | None = None,
) -> Iterator[bool]:
    """Pool.claim on the installed pool; True without owning anything when none is installed."""
```

- The owned set is the one `Pool.start` checks; the claim adds to it and removes from it under the pool's condition.
- `Pool.start` returns `None` (not started) when its keys meet `owned` or `_wanted`.
- The wait loop: `cond.wait(CLAIM_SLICE_S)` with a new module constant `CLAIM_SLICE_S = 0.25` in `pool.py`, equal to `loop.SLICE_S` (`pool` must not import `loop`), re-checking the keys and `stopping()` after each slice. `on_wait(busy)` is called once, after releasing the condition and before the first wait.
- A `finally` removes the claim's owned and wanted keys and calls `cond.notify_all()`.

### `src/beads_orch/loop.py`

- `run` calls `pool.install_pool(p)` where it calls `pool.install(...)` for the admission and `pool.uninstall_pool()` in the same `finally` as `pool.uninstall()`.

### `src/beads_orch/pipeline.py` (Decision 2)

- Imports `pool` (it sits beside `journal`, below `pipeline`, so the dependency direction holds; `docs/architecture.md` lists the new import).
- `_release_steps`: after steps 1–2, `with pool.claim({pool.target_key(db, rb), pool.target_key(db, base)}, wait=True, stopping=ctx.stopping, on_wait=...) as ok:`; `on_wait` picks the base when its key is in `busy`, else `rb`, and logs once; on `not ok`, return `Outcome("wait", f"release waits for the merge queue of {branch}")`; otherwise run the remaining steps 3–5 as today inside the block.

Error paths: a stop while waiting gives `wait` with the recorded `release` fields kept; errors of steps 3–5 are caught by `_release` as today, and the claim ends with the block.

### `src/beads_orch/gitops.py` (Decision 3)

- `ticket_worktree`: `with pool.claim({pool.target_key(db, branch)}, wait=False) as ok:`; when `ok`, call `sync_integration` as today (`None` on conflict or `retry`); when not, log `<tid>: <branch> is merging; base merge left to its merges` and go on to create the worktree from the branch as it is.

### Tests (offline; `tests/fakes/` unchanged)

- REQ-292, unit, `tests/unit/test_pool.py` (`test_req292_…`, threads and events only, no wall-clock assertion): free keys, owned without wait, owned with wait (and `Pool.start` refused while waiting and holding), stop while waiting, exception in the block, no installed pool.
- REQ-292, integration, `tests/integration/test_pool_loop.py`: at `max_parallel = 2`, "Release waits for a merge gate", "Merge waits for the release", "Release gate runs next to merges"; at `max_parallel = 1`, "One job at a time" and `test_req263_default_stays_serial` unchanged.
- REQ-292, integration, `tests/integration/test_pipeline_release.py`: "Stop while waiting"; the existing release tests (ADR-0050's included) pass unchanged without an installed pool.
- REQ-105, integration, `tests/integration/test_req_change_integration_sync.py` (`test_req105_…` "Merge into the integration branch runs"); the existing REQ-105 and conflict tests pass unchanged.

### Docs

`docs/architecture.md` (worker pool: claims, wanted keys, the release claim; `pipeline` imports `pool`), `docs/extending.md` ("Change pipeline": the release wait; "Integration branches": the skipped sync), `changelog.d/+merge-queue.fixed.md`.

## Migration

- Workspaces: nothing to do. No `orch.toml` or `machine.toml` key; the behaviour applies from the next run at `max_parallel ≥ 2`, and nothing changes at `max_parallel = 1`.
- Existing `state.json` entries, including one held at `release`, load and resume unchanged.
- Rollback: an older orch runs the release and the dispatch sync without the claim, as before.
- This repo's Workflow follow-up (`openspec/changes/merge-queue/tasks.md`):
  - after archive, close `beads-orch-wx05` if `close-candidates` does not close it through the `Candidates:` line, with a reason naming the change;
  - no `orch.toml` or `machine.toml` change for this repo;
  - measurement for two weeks at `max_parallel = 2`, counting in the orch log `merge waits (moved)` (with their extra merge-gate seconds from the journal; baseline 0 in 579 merges at `max_parallel = 1`), `release waits for the merge queue of` (with the time to the release's `done`) and `is merging; base merge left to its merges`; if merges still lose races to orch's own moves or release waits get long, file a candidate (FIFO across queues or speculative batching).
