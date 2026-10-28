# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The decision record is ADR-0052. Task 1.1 reserves the requirement number of the ADDED requirement with `orch-agent ids REQ- --count 1` and writes exactly the printed id; this file calls it `<n>`. The command failed when this change was written (`beads-orch-ql92`). If it still fails, the ticket asks instead of guessing. The MODIFIED requirement keeps REQ-105.

No new e2e test: the claim is a pool primitive (unit), and its uses are one release step or one dispatch over temporary repos with the fake gate and the fake `bd` (integration). `tests/fakes/` does not change, and no existing test is weakened.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0052-merge-queue.md`.
  - Content: design Decisions 1–4, their rejected alternatives, the invariants, the risks and the requirement numbers. It amends ADR-0046 (a job can claim target keys from inside, with wanted keys refused by `Pool.start`; the base sync at dispatch skips a busy integration branch) and ADR-0050 (the moves of steps 3–5 run under the claim; the rejected "hold ticket merges into the base while the release runs" is narrowed to steps 3–5). It builds on ADR-0019 and ADR-0026 Decision 6.
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style. Mark ADR-0046 and ADR-0050 as amended by ADR-0052 in their status lines.
  - Add `REQ-<n>` to the "Requirement index" of `docs/security/threat-model.md`: class `spec`, `parallel-dispatch: A job claims a target before it moves it`. Add one sentence to the mitigation of the parallel-dispatch row: a pipeline step that moves a shared branch claims its target key, so orch's own moves of one branch are serialised in process, while `merge_into`'s compare-and-swap guards moves by other processes.
  - Files: `docs/adr/0052-merge-queue.md`, `docs/decisions.md`, `docs/adr/0046-parallel-dispatch.md` (status line), `docs/adr/0050-release-step-holds.md` (status line), `docs/security/threat-model.md`.
  - Verify: the ADR names the candidate `beads-orch-wx05` and says that no `orch.toml`, `machine.toml`, `state.json`, result-file or journal field is added and that the change is not BREAKING. The doc checks and the requirement-index guard (unit) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Claim in the pool

- [ ] 2.1 In `pool.py` (design Decision 1):
  - `Pool.claim(keys, *, wait, stopping, on_wait=None)` is a context manager that yields `True` with the keys owned, or `False`;
  - with `wait=True`, the keys are wanted while the claim waits, in slices of at most 0.25 s, until they are free or `stopping()` is true; `on_wait(busy)` is called once, outside the pool's condition, with the busy keys before the first wait;
  - `Pool.start` refuses keys that meet a wanted key;
  - the claim removes its owned and wanted keys at the end of the block in every case and notifies the condition;
  - module-level `install_pool(p)`, `uninstall_pool()` and `claim(keys, *, wait, stopping=lambda: False, on_wait=None)`, which yields `True` without an installed pool;
  - `loop.run` installs its `Pool` where it installs the admission and removes it in the same `finally`.
  - Files: `src/beads_orch/pool.py`, `src/beads_orch/loop.py`, `tests/unit/test_pool.py`.
  - Verify (unit, `tests/unit/test_pool.py`, threads and events only, no wall-clock assertion): `test_req<n>_…` parametrized over:
    - "Free keys": `True`, the keys are owned inside the block and free after it;
    - "Owned, no wait": `False` at once, nothing owned;
    - "Owned, wait": the claim returns after the owning job ends, and `Pool.start` of a job with a claimed key returns `None` both while the claim waits and while it holds;
    - "Stop while waiting": `stopping` set, `False`, no wanted key left;
    - "Exception in the block": the keys are freed;
    - "No pool": `True`.
  - TEST: `python -m pytest -q tests/unit/test_pool.py`

## 3. The release claims its branches

- [ ] 3.1 In `pipeline._release_steps` (design Decision 2): after steps 1–2, the remaining steps 3–5 run inside `pool.claim({target_key(db, rb), target_key(db, base)}, wait=True, stopping=ctx.stopping)`.
  - Before waiting, log once `pipeline <db>: release waits for the merge queue of <branch>` (the base first when both are busy), from the claim's `on_wait` callback.
  - On `False`, return `Outcome("wait", "release waits for the merge queue of <branch>")`.
  - Files: `src/beads_orch/pipeline.py`, `tests/integration/test_pipeline_release.py`, `tests/integration/test_pool_loop.py`.
  - Verify:
    - Integration `tests/integration/test_pool_loop.py`, `test_req<n>_…` at `max_parallel = 2` with the fake gate (the gate blocks on an event the test controls) and a repo with `steps = ["release"]`. "Release waits for a merge gate": A's merge job into `develop` holds its gate when the release reaches step 3; the log has the wait line once; A merges with one merge gate line in the journal; then `main` has the release merge and `develop` contains `main`. "Merge waits for the release": B becomes ready while the release waits; B's merge starts only after the release step ended (order of the journal lines). "Release gate runs next to merges": a merge into `develop` ends while the release gate is held. "One job at a time": with `max_parallel = 1`, no wait line, and the existing `test_req263_default_stays_serial` passes unchanged.
    - Integration `tests/integration/test_pipeline_release.py`: "Stop while waiting" (an installed `Pool` whose target key `develop` is owned, `stopping` true: the outcome is `wait`, `main`, `develop` and the tags are unchanged, `release.commit` is kept, and a second tick without the owner finishes the release). The existing release tests, ADR-0050's included, pass unchanged without an installed pool.
  - TEST: `python -m pytest -q tests/integration/test_pipeline_release.py tests/integration/test_pool_loop.py`

## 4. Dispatch sync skips a busy integration branch

- [ ] 4.1 In `gitops.ticket_worktree` (design Decision 3): the `sync_integration` call runs inside `pool.claim({target_key(db, ticket_base(db, i, s))}, wait=False)`. On `False`, skip the sync, log `<tid>: <branch> is merging; base merge left to its merges` and go on to create the worktree.
  - Files: `src/beads_orch/gitops.py`, `tests/integration/test_req_change_integration_sync.py`.
  - Verify (integration, temporary repos, an installed `Pool` that owns `target:<db>:feature/x`): `test_req105_…` "Merge into the integration branch runs": `develop` moved, the worktree is created from the unchanged `feature/x` tip, the log line appears, and no `orch: merge develop into feature/x` commit exists. A second call without the owner merges `develop` as today. `test_req105_unit_clean_base_change_is_in_the_branch_before_the_next_worktree` and the conflict tests pass unchanged.
  - TEST: `python -m pytest -q tests/integration/test_req_change_integration_sync.py tests/integration/test_change_merge.py`

## 5. Docs

- [ ] 5.1 Update the docs and write the user-facing fragment:
  - `docs/architecture.md`, worker pool: keys can be claimed from inside a job; wanted keys hold back new jobs; the release claims `release_branch` and the base for steps 3–5;
  - `docs/extending.md`: in "Change pipeline", the release waits for running merges into `main` or the base before it moves them (the log line); in "Integration branches", the base sync before a worktree is skipped while a merge into the integration branch runs (the log line);
  - `changelog.d/+merge-queue.fixed.md`: with `max_parallel` above 1, the release step no longer moves `main` or the base branch while a merge into it runs its gate, and starting a change's ticket no longer moves the integration branch under a running merge, so these merges no longer repeat their merge gate.
  - Files: `docs/architecture.md`, `docs/extending.md`, `changelog.d/+merge-queue.fixed.md`.
  - Verify (unit): the doc and extending tests pass; `towncrier build --draft --version 0.0.0` lists the fragment.
  - TEST: `python -m pytest -q tests/unit/test_extending.py && towncrier build --draft --version 0.0.0`

## 6. Integration

- [ ] 6.1 Run the merge gate command and `openspec validate merge-queue --strict` on the integration branch.
  - Verify: both pass.

## Workflow follow-up

- After archive, close `beads-orch-wx05` if `close-candidates` does not close it through the `Candidates:` line, with a reason naming the change.
- No `orch.toml` or `machine.toml` change: the behaviour needs no key.
- Measurement (the saving is a hypothesis): during the first two weeks at `max_parallel = 2`, count in the orch log:
  - `merge waits (moved)`, and their extra merge-gate seconds from the journal (baseline: 0 in 579 merges at `max_parallel = 1`);
  - `release waits for the merge queue of`, and the time from that line to the release's `done`;
  - `is merging; base merge left to its merges`.

  Compare them with the same counts on the orch version before this change, if it ran at `max_parallel = 2`. If merges still lose races to orch's own moves, or release waits get long, file a candidate (FIFO across queues or speculative batching).
