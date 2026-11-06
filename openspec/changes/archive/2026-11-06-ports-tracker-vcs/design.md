# Design

## Context

ADR-0119 Decision 4 and `docs/architecture-target.md` define ports (`ports/`, standard library, `core` and `ports` only) and adapters (`adapters/`, which may wrap legacy modules). The groundwork left two stubs:

- `ports/tracker.py`: `Tracker` with `get`, `ready`, `create`, `set_metadata`, `close`, and `Issue = Mapping[str, object]`.
- `ports/vcs.py`: `Vcs` with `head`, `worktree`, `update_ref`, `merge_into`, and `MergeOutcome(commit, conflicts)`. ADR-0119 says the candidate that first uses a port completes it and may change its methods.

Today:

- `beads.py` runs `bd` through `beads.bd(db, *args, js, check, fresh)`, which serialises per database, counts calls, and serves reads from the pass cache. Its named functions (`issue`, `ready`, `open_issues`, `all_issues`, `bd_create`, `create_child`, `claim`, `set_status`, `label_add`, `label_rm`, `set_metadata`, `unset_metadata`, `comment_add`, `notes_append`, `title_set`, `set_priority`, `set_parent`, `dep_add`, `bd_close`) are the tracker operations. Twelve calls elsewhere use `bd(...)` directly.
- `gitops.merge_into(db, branch, target, *, allowed, trailers)` builds a two-parent commit with `git commit-tree` and moves the target through `_move_branch(db, target, new, old, *, allowed, msg)`: `update-ref <ref> <new> <old>` when no checkout has the target, or `merge --ff-only` in the one clean checkout. Both return `(ok, kind, why)` with the kinds `refused`, `env`, `conflict` and `checkout`. `_branch_lock` orders threads per (repo, branch). `checkouts_of` reads `git worktree list --porcelain -z`.

## Goals / Non-Goals

**Goals:** complete the Tracker and Vcs ports from what orch does today, implement them as adapters, give the tests in-memory fakes of the same ports with contract tests against both, and leave one implementation of each primitive the ports cover, with feature parity.

**Non-Goals:** moving every caller of `beads.py` and `gitops.py`; the other five ports; the review-branch push; replacing the fake `bd` or the existing module patches; any change a user can see.

## Decisions

### Decision 1: The ports are completed from today's operations, in today's shapes

`Tracker` (one database per instance):

- reads: `get(id) -> Issue | None`, `get_many(ids) -> Sequence[Issue]`, `ready()`, `open()`, `all(label: str | None = None, limit: int = 0)`, `memories() -> Mapping[str, str]`;
- writes: `create(title, description, *, type, parent, labels, priority, metadata) -> str`, `claim(id) -> str | None` (the holder when another agent holds it), `set_status`, `reopen`, `set_assignee`, `add_label`, `remove_label`, `set_metadata`, `unset_metadata`, `comment`, `append_notes`, `set_title`, `set_priority`, `set_parent`, `add_dependency(blocked, blocker, type) -> bool`, `close(id, reason)`.

`Vcs` (one repo per instance):

- `resolve(rev, *, at: Path | None = None) -> str | None` (the old `head`; `at` is a worktree, default the repo);
- `is_ancestor(old, new) -> bool`, `checkouts(branch) -> tuple[Path, ...]` (raises `VcsError` when the registry cannot be read, as `checkouts_of` raises today);
- `worktree(path, branch, base) -> Path`: reuse an existing folder; otherwise prune, then add the branch, or create it from `refs/heads/<base>`;
- `update_ref(ref, new, old: str | None, message="") -> bool`: compare-and-swap; `old=None` creates and never overwrites; `delete_ref(ref) -> None`;
- `move_branch(target, new, old, *, allowed, message) -> MoveOutcome` and `merge_into(source, target, *, allowed, trailers=()) -> MergeOutcome`.

`MoveOutcome` and `MergeOutcome` are frozen dataclasses with `ok`, `kind` (`""`, `refused`, `env`, `conflict` or `checkout`) and `why`; `MergeOutcome` adds `commit`. The stub field `conflicts` is dropped: `merge_into` never merges content, it refuses when the target is not an ancestor (precondition `ensure_base`). Both Protocols are `runtime_checkable`. Issue rows stay `Mapping[str, object]`: typed issues belong to the record work (C1–C3).

Rejected: keeping the five-method stub and adding methods only as callers need them. The fakes and contract tests would then cover only a part, and every later step would extend three files and the contract at once. Also rejected: a generic `run(*args)` on the tracker. It is the raw `bd` call this change removes.

### Decision 2: `beads.py` stays the implementation; the adapter wraps it

`adapters/beads.py` has `BeadsTracker(db)`, each method one call of a `beads.py` function, and `tracker(db) -> BeadsTracker`. The operations without a named function today (`get_many`, `all` by label or limit, `reopen`, `set_assignee`, `memories`) become functions of `beads.py`, so the adapter still never builds `bd` arguments itself and the pass cache, counting and lock apply to them. The twelve raw calls move to the adapter, each with its arguments and error handling unchanged (`check=False` sites keep tolerating a failure).

Rejected: moving `beads.py` into the adapter. 33 test files patch `beads` attributes; moving the module without its callers breaks them (architecture-target "Layers"). It moves when its callers do.

### Decision 3: The branch mover moves into the git adapter

`adapters/git.py` has `GitVcs(db)` and `vcs(db) -> GitVcs`. The code of `_move_branch`, `_merge_into_locked`, `merge_into`, `_branch_lock` and `checkouts_of` moves there unchanged in its git arguments, refusals, kinds and messages, and is removed from `gitops.py`. `gitops.worktree` keeps naming the branch and recording it, and calls `vcs(db).worktree(...)` for the git part. `keep_replanned` uses `update_ref(ref, sha, None)` and `prune_replanned` uses `delete_ref`. `gitops._head` becomes a call of `resolve`, so one implementation remains and its 28 callers and their patches keep working. The 9 call sites read `outcome.ok`, `outcome.kind` and `outcome.why` instead of unpacking a tuple. `movable` and `release_movable` stay in `gitops.py`: they are policy, passed in as `allowed`.

`adapters/git.py` imports only `core`, `ports`, `config` and `util` at module level, so `gitops` can import it without a cycle.

Rejected: the adapter wrapping `gitops.merge_into`. ADR-0019 wants one mover; a wrapper leaves the security-critical code in a 4632-line legacy module and gives later steps two names for it. Also rejected: moving all `git` calls of `gitops.py`. That is most of the module, far beyond one change; the detached worktrees and gate paths move with their callers.

### Decision 4: In-memory fakes beside the fake `bd`

`tests/fakes/tracker.py` has `MemoryTracker`: a dict of issues with status, labels, metadata, notes, comments, dependencies and claims, with ids `<prefix>-<n>` and children `<parent>.<n>`. `tests/fakes/vcs.py` has `MemoryVcs`: commits with parents, a ref map, a checkout map with a dirty flag, and worktree paths under a given root without touching git. Both follow the semantics the contract tests fix (Decision 5), not their own. The fake `bd` binary stays: it is what the Beads adapter runs against.

Rejected: making the fake `bd` the only fake. Every test that uses it starts processes, and a unit test of a service needs a fake without processes (the gain `beads-orch-6y3y` asked for). Also rejected: `unittest.mock` stand-ins. They check calls, not behaviour, which is what the module patches do today.

### Decision 5: Contract tests are one suite per port, parametrized over both

`tests/integration/test_contract_tracker.py` runs each case against `BeadsTracker` over the fake `bd` (the workspace fixture) and against `MemoryTracker`. `tests/integration/test_contract_vcs.py` runs each case against `GitVcs` over a temporary git repo and against `MemoryVcs`. A case states behaviour only through the port. Each suite also checks that the fake and the adapter are instances of the `runtime_checkable` Protocol and that each public method's `inspect.signature` equals the Protocol's. The suites are integration tier because one parameter starts processes (ADR-0020).

Rejected: separate tests per implementation. They drift, which is what contract tests prevent.

### Decision 6: Boundary checks in the gate

`tests/unit/test_port_boundaries.py` parses every module of `src/beads_orch` and fails when:

- a module other than `beads.py` calls `bd` imported from `beads`, or `beads.bd`;
- a module other than `adapters/git.py` passes the string `update-ref` or `commit-tree` to a call;
- any module defines or imports `merge_into` or `_move_branch` other than as a `GitVcs` method.

Rejected: a review rule without a test. The single-mover rule is REQ-101; it needs a check that a later edit cannot slip past.

## Invariants

- **No push, branch moves only through `merge_into`:** kept. The mover moves into `adapters/git.py` with its compare-and-swap, the clean-checkout fast-forward, the required `allowed` predicate and the refusal of any other target. Decision 6 makes it the only module that writes branch refs. No push is added; `push_review_branch` (ADR-0090) is untouched. REQ-101, AGENTS.md, the threat model and the DFD name the new place.
- **A plugin hook never stops the loop:** untouched. No hook call moves.
- **Agent output is untrusted:** unchanged. Issue rows from the tracker stay data; ids and labels go to `bd` as separate arguments as today. No ticket text reaches `git` except as today (branch names from `slug`).
- **Tests stay offline:** the contract tests use the fake `bd` and temporary git repos only.
- **Compatibility:** `orch.toml`, `state.json`, the Beads orch record and the result file are unchanged.

## Risks / Trade-offs

- [Tests that patch `gitops.merge_into` or `gitops._move_branch` (17 files)] → they move to `vcs` patched on the calling module or to `MemoryVcs`, and still assert the same refusals and moves (migration rule 2).
- [Tests that patch `gitops.git` to fake the mover's git calls] → those calls now run in `adapters.git`; such a test patches `adapters.git.git` instead, unchanged in what it checks.
- [The fakes drift from the adapters] → the contract suites run in every gate; a case added for the adapter runs against the fake too.
- [Import cycles: `state` imports `beads`, `beads` imports `state` lazily] → `adapters/beads.py` imports `beads` at module level and legacy modules import `adapters.beads` inside the function where a cycle would close.
- [Added test time] → two suites, a few dozen cases. The Workflow follow-up measures it.

## Migration Plan

No `orch.toml` change and no action for workspaces. Rollback: revert the change; no stored data changed.
