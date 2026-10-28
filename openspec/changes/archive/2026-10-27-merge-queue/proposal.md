# Proposal

## Why

- **orch already queues its own merges per target, except two moves.** Since parallel dispatch (ADR-0046), `loop._merge_queues` groups the ready-to-merge units by `(repo, ticket_base)`. Each group runs as one pool job that holds `pool.target_key(db, target)` for the whole `ensure_base` + merge gate + `merge_into`. Ticket merges and change merges into one target therefore do not race each other. Two moves of a shared branch run without that key:
  - **The release step** (`pipeline._release_steps`, pool key `pipeline:<repo>` only) merges the release commit into `release_branch` (step 3) and the release branch back into the base (step 5). A merge job into the base can run its merge gate at the same time. When the merge back moves the base first, that merge loses the compare-and-swap (`target moved`), merges the base again and re-runs its full merge gate (about 540 s off-hours, 930–990 s in the office profile, from the candidate). When the ticket merge moves the base first, step 5 merges the base into the release branch without a gate (ADR-0050 Decision 1, protected by the changelog diff guard) and waits (`<base> moved during the merge back; merging again`).
  - **The base sync at dispatch** (`gitops.ticket_worktree` → `sync_integration`, called from a ticket job that holds only `ticket:<repo>:<id>`) moves a change's integration branch. A member merge job into that integration branch that already ran `ensure_base` and its gate then loses its compare-and-swap in the same way and re-runs its gate.
- **Observed so far:** the release hold `beads-orch-72fq` on 2026-10-27 (candidate `beads-orch-gjf0`) came from a ticket merged between the change merge and the release; ADR-0050 fixed that hold. `/workspaces/orch-console.log` has 0 `merge waits (moved)` lines in 579 merges up to 2026-10-27, because `max_parallel = 1` runs one job at a time (each offer drains). The race needs `max_parallel ≥ 2`, which the parallel-dispatch rollout sets from about 2026-10-28.
- **The saving is not measured.** How many lost merges and re-run gates this removes is a hypothesis until the first weeks at `max_parallel = 2` are counted. The requirements below therefore only order moves that would race; with `max_parallel = 1` they keep the current behaviour. The Workflow follow-up in `tasks.md` measures it.

This change takes the candidate `beads-orch-wx05`.

Candidates: beads-orch-wx05

## What Changes

- **A job can claim a target briefly.** The worker pool gets a claim of keys from inside a running job. A claim takes keys no other job owns and gives them back at its end. While a claim waits, the pool starts no new job on those keys, so a stream of merge jobs cannot keep it waiting. Without a running pool (the serial `pipeline.tick`, tests) a claim always succeeds at once, as today.
- **The release step claims the branches it moves.** Before steps 3–5 (merge into `release_branch`, tag, merge back), `release` claims the target keys of `release_branch` and the base branch together and holds them until the step ends. It waits while a merge job into either branch runs, logging `pipeline <db>: release waits for the merge queue of <branch>` once. The version, the release gate and the release commit (steps 1–2) run without the claim, so ticket merges are not blocked during the release gate. A stop request ends the wait. The step then returns `wait` and resumes from its recorded state.
- **The base sync at dispatch skips a busy integration branch.** Before `ticket_worktree` merges the base into a change's integration branch, it tries to claim that branch's target key without waiting. When a merge job into the integration branch runs, it skips the sync, logs `<tid>: <branch> is merging; base merge left to its merges` and creates the worktree from the integration branch as it is. The next sync (the next dispatch, or the member merge, which syncs first) brings the base in.
- **Unchanged:** `merge_into`'s compare-and-swap stays the guard against moves outside orch (hand merges), and ADR-0050's guarded merge of a moved base into the release branch stays for tickets merged between the change merge and the release.

No new `orch.toml` key, `machine.toml` key, `state.json` field, result-file field, journal field, hook event, kind, label, CLI command, module or dependency. New log lines: the release wait and the skipped dispatch sync. Not BREAKING for `orch.toml`, `state.json`, result files or the journal.

Out of scope:
- **FIFO order, starvation guards across merge queues and speculative batching** (Zuul/bors style), as the candidate asks, unless the measurement shows waits.
- **Gating the merge back as an entry of the base's merge queue.** ADR-0050 rejected a full gate on the merge back. With the claim, a ticket merge can no longer move the base during steps 3–5, so the ungated merge only covers merges before the release, behind the diff guard.
- **Hand merges outside orch.** They stay caught by the compare-and-swap.
- **Plugin step kinds that move branches.** The claim is internal to `pool.py` and not documented as an extension point here.
- **Several orch processes per workspace** (`beads-orch-1t6`, `beads-orch-4bz`). Keys stay in-process.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `parallel-dispatch`: a job claims a target before it moves it outside its own keys; the release step does so for `release_branch` and the base branch.
- `change-integration`: the base sync before a ticket worktree is skipped while a merge into the integration branch runs.

## Impact

- **Code:** `pool.py` (`Pool.claim`, the waiting reservation in `Pool.start`, and a module-level `claim` on the installed pool, installed and removed by `loop.run` like the admission), `pipeline.py` (`_release_steps` claims before steps 3–5 and returns `wait` on a stop), `gitops.py` (`ticket_worktree` tries the claim before `sync_integration`).
- **Tests:** offline. Unit tests in `tests/unit/test_pool.py` (claim, reservation, stop, no pool). Integration tests in `tests/integration/test_pool_loop.py` (a release step and a merge job into `develop` at `max_parallel = 2` do not overlap; `max_parallel = 1` unchanged), `tests/integration/test_pipeline_release.py` (the claim covers steps 3–5 only; stop during the wait) and `tests/integration/test_req_change_integration_sync.py` (the skipped dispatch sync). `tests/fakes/` unchanged. No new e2e test.
- **Docs:** ADR-0052 and its line in `docs/decisions.md`; ADR-0046 and ADR-0050 marked as amended; the requirement index and the parallel-dispatch rows of `docs/security/threat-model.md`; `docs/architecture.md` (pool keys and claims); `docs/extending.md` (the release wait, the integration-branch sync); one `fixed` fragment.
- **Invariants:** no push, no tag moved, no new `git merge`. Branches move only as today. The change only adds waiting before moves orch already makes. Hooks never stopping the loop is not touched.
