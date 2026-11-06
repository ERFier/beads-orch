# Proposal

## Why

- **Step P1 of the approved rework.** The user approved the architecture rework on 2026-11-05 (~08:20 UTC, ADR-0119). ADR-0119 Decision 4 puts each part of the outside world behind a `typing.Protocol` in `ports/`, with adapters in `adapters/`, and says that the test fakes implement the same Protocols and contract tests run against both. The groundwork (`beads-orch-7eqh`) added only stubs: `ports/tracker.py` (5 methods) and `ports/vcs.py` (4 methods and `MergeOutcome`). Nothing implements or imports them, and `adapters/` holds only its `__init__.py` (`beads-orch-1yw7`). The candidate also covers the closed `beads-orch-6y3y` (contract fakes).
- **Code facts (develop, 2026-11-05, `grep`).**
  - `beads.py` (923 lines) is the only code that starts `bd`, through `beads.bd`. Twelve calls of `bd(...)` in seven other modules bypass its named functions: 5 in `agents.py` (`reopen`, `--assignee`, `--set-metadata`, `--unset-metadata`, `label remove`), 2 in `cli.py`, one each in `approval.py`, `decisions.py`, `doctor.py`, `graph.py` and `state.py` (`memories`).
  - The branch mover of ADR-0019 is `gitops.merge_into` and `gitops._move_branch` in `gitops.py` (4632 lines). They are called at 4 sites in `gitops.py` and 5 in `pipeline.py`. `git update-ref` runs at 3 sites, all in `gitops.py` (the mover, `keep_replanned`, `prune_replanned`). REQ-101 and the threat model name `gitops._move_branch` as the single mover.
  - The tests fake the outside world in two ways: the fake `bd` (a Go binary with a Python fallback, `tests/fakes/bd`) behind `PATH`, and module attributes patched one by one: `gitops.git` 44 times, `beads.bd` 18 times, `gitops.merge_into` 10 times and `gitops._move_branch` 7 times. No in-process fake of the tracker or of git exists, and nothing checks that a patched stand-in behaves like the real call.

**No saving is claimed.** The change adds two contract-test files that start the fake `bd` and `git`. It does not claim to make the suite faster; the Workflow follow-up measures the added test time.

Candidates: beads-orch-1yw7

Coverage: beads-orch-1yw7 full

## What Changes

- **The Tracker port is complete (REQ-593).** `ports/tracker.py` gets every operation orch performs on Beads: read one or several issues, list ready, open and all issues (optionally by label), create, claim, set status, reopen, set the assignee, add and remove labels, set and unset metadata, comment, append notes, set title, priority and parent, add a dependency, close, and read the memories.
- **The Beads adapter (REQ-594).** `adapters/beads.py` gets `BeadsTracker(db)`, which implements the port over `beads.py` (its `bd` runner, pass cache, call counting and per-database lock stay there). The twelve raw `bd(...)` calls outside `beads.py` move to the adapter, through new named functions of `beads.py` where none exists. No module other than `beads.py` calls `beads.bd`.
- **The Vcs port and the git adapter (REQ-595).** `ports/vcs.py` gets: resolve a revision, ancestry, the checkouts of a branch, a worktree of a branch, a compare-and-swap ref update (create-only when there is no old value), a ref delete, the branch move of ADR-0019, and `merge_into`. `adapters/git.py` gets `GitVcs(db)`. The mover, `merge_into`, the branch lock and `checkouts_of` move from `gitops.py` into the adapter with their rules, kinds and messages unchanged.
- **One mover (REQ-596).** `gitops.merge_into`, `gitops._move_branch`, `gitops._merge_into_locked` and `gitops.checkouts_of` are removed. Their 9 call sites in `gitops.py` and `pipeline.py`, and `keep_replanned`/`prune_replanned`, use the git adapter. No module other than `adapters/git.py` runs `git update-ref` or `git commit-tree`. A gate test enforces this and REQ-594's boundary.
- **Fakes implement the ports (REQ-597).** `tests/fakes/tracker.py` (`MemoryTracker`) and `tests/fakes/vcs.py` (`MemoryVcs`) are in-memory implementations with the same method names and signatures as the Protocols.
- **Contract tests (REQ-598).** One contract suite per port runs the same cases against the adapter (over the fake `bd`, and over temporary git repos) and against the in-memory fake. The tests that patched `gitops.merge_into` or `gitops._move_branch` move to the adapter or to `MemoryVcs`, unchanged in what they check.
- **Docs.** ADR-0125, `docs/architecture.md` (module map, the merge section), `docs/architecture-target.md` (P1 done), `docs/extending.md` (ports and fakes), `AGENTS.md` and the security documents that name `gitops.merge_into` or `gitops._move_branch` (REQ-101's wording, the threat model, the DFD).

New:
- ports: the completed `Tracker` and `Vcs` Protocols, `MergeOutcome` with `kind` and `why`, and `MoveOutcome`;
- adapters: `adapters/beads.py` (`BeadsTracker`, `tracker(db)`) and `adapters/git.py` (`GitVcs`, `vcs(db)`);
- test fakes: `MemoryTracker`, `MemoryVcs`.

No new `orch.toml` key, state field, CLI command, hook event, Beads label, metadata key, result-file field, log line or dependency. No user-visible mechanism is added or changed, so no guide page, feature registration or changelog fragment (proposer rule 7, AGENTS.md must-do 3).

Out of scope:
- Moving the other callers of `beads.py` and `gitops.py` onto the ports. They move when a later step touches them (candidate text; the merge service B1 `beads-orch-ycti` is the first user of both ports). `beads.py` stays the implementation of the `bd` calls; the adapter wraps it (architecture-target "Layers").
- The detached `git worktree add` sites (gate, release, auto-merge, integration sync, throwaway clones) and `gitops._head`'s 28 callers. `_head` delegates to the adapter's revision lookup so one implementation remains.
- The other ports (`AgentRunner`, `GateRunner`, `Notifier`, `ReviewHost`, `SpecFormat`) and the review-branch push (`gitops.push_review_branch`, ADR-0090).
- Replacing the fake `bd` binary or the existing module patches in other tests.
- Any change of behaviour: refusals, kinds, messages, journal lines and the order of `bd` calls stay as they are (migration rule 2).

## Capabilities

### New Capabilities

- `tracker-vcs-ports`:
  - The Tracker port covers what orch does with Beads (REQ-593).
  - The Beads adapter is the only way past `beads.py` to `bd` (REQ-594).
  - The Vcs port and the git adapter cover refs, worktrees and merges (REQ-595).
  - Branch refs are written only by the git adapter (REQ-596).
  - Test fakes implement the ports (REQ-597).
  - Contract tests run against the adapter and the fake (REQ-598).

### Modified Capabilities

None. `merge-mechanics` keeps its requirements: merges without a working copy, moves only from the checked head, fast-forward of a clean checkout. They hold unchanged, now inside the git adapter.

## Impact

- **Code:**
  - `ports/tracker.py`, `ports/vcs.py`: completed Protocols, marked `runtime_checkable`.
  - `adapters/beads.py` (new): `BeadsTracker` over `beads.py`.
  - `adapters/git.py` (new): `GitVcs` with the mover, `merge_into`, the branch lock, the checkouts lookup, the ref primitives and the worktree primitive.
  - `gitops.py`: the mover, `merge_into`, `_merge_into_locked`, `_branch_lock` and `checkouts_of` removed; `do_merge`, `_merge_change`, `sync_integration`, `release_worktree`, `keep_replanned`, `prune_replanned` and `worktree` call the adapter; `_head` delegates to it.
  - `pipeline.py`: the release merges and moves call the adapter.
  - `agents.py`, `approval.py`, `cli.py`, `decisions.py`, `doctor.py`, `graph.py`, `state.py`: their raw `bd` calls go through `BeadsTracker`.
- **Tests:**
  - `tests/fakes/tracker.py`, `tests/fakes/vcs.py` (new).
  - `tests/integration/test_contract_tracker.py`, `tests/integration/test_contract_vcs.py` (new), and `tests/unit/test_port_boundaries.py` (new, AST).
  - The 17 test files that use `merge_into` or `_move_branch` move to the adapter or `MemoryVcs`, unchanged in what they check. No test is weakened or removed.
- **Invariants:** no push is added, the review-branch push is untouched. Branch refs still move only by compare-and-swap or a clean checkout's fast-forward, now in one module. Hooks are untouched. Ticket text stays untrusted data and never becomes an argument except the `TEST:` line, as today (design "Invariants").
