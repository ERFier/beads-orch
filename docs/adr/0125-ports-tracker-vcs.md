# ADR-0125: The Tracker and Vcs ports, their adapters and fakes, and the single mover in the git adapter

Status: Accepted · Date: 2026-11-05 · Ticket `beads-orch-vc9n8.3` · Change `ports-tracker-vcs` (capability `tracker-vcs-ports`, REQ-593 to REQ-598) · Candidate `beads-orch-1yw7` (also covers the closed `beads-orch-6y3y`) · Implements [ADR-0119](0119-target-architecture.md) Decision 4 for the Tracker and Vcs ports · Amends [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) in where the single mover lives (`adapters/git.py`), not in what it does

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0168](0168-legacy-dissolution.md) (D2): beads.py moved into adapters/beads (was: stays, adapter wraps it); git adapter became a package.

## Context

This is step P1 of the architecture rework the user approved on 2026-11-05 (~08:20 UTC, [ADR-0119](0119-target-architecture.md)). ADR-0119 Decision 4 puts each part of the outside world behind a `typing.Protocol` in `ports/`, with adapters in `adapters/`; the test fakes implement the same Protocols and contract tests run against both. ADR-0119 also says that the port stubs are guesses and the candidate that first uses a port completes it and may change its methods.

Facts on `develop`, 2026-11-05 (`grep`):

- **Stubs only.** The groundwork (`beads-orch-7eqh`) added `ports/tracker.py` with a five-method `Tracker` (`get`, `ready`, `create`, `set_metadata`, `close`) and `ports/vcs.py` with a four-method `Vcs` (`head`, `worktree`, `update_ref`, `merge_into`) and `MergeOutcome(commit, conflicts)`. Nothing implements or imports them, and `adapters/` holds only its `__init__.py`.
- **Raw `bd` calls.** `beads.py` (923 lines) is the only code that starts `bd`, through `beads.bd(db, *args, js, check, fresh)`, which serialises per database, counts calls and serves reads from the pass cache. Twelve calls of `bd(...)` in seven other modules bypass its named functions: 5 in `agents.py` (`reopen`, `--assignee`, `--set-metadata`, `--unset-metadata`, `label remove`), 2 in `cli.py`, and one each in `approval.py`, `decisions.py`, `doctor.py`, `graph.py` and `state.py` (`memories`).
- **The mover.** The branch mover of ADR-0019 is `gitops.merge_into` and `gitops._move_branch` in `gitops.py` (4632 lines), with `_merge_into_locked`, `_branch_lock` and `checkouts_of`. They are called at 9 sites: 4 in `gitops.py` and 5 in `pipeline.py`. `git update-ref` runs at 3 sites, all in `gitops.py` (the mover, `keep_replanned`, `prune_replanned`). REQ-101 and the threat model name `gitops._move_branch` as the single mover.
- **How tests fake the outside world.** Two ways: the fake `bd` (a Go binary with a Python fallback, `tests/fakes/bd`) behind `PATH`, and module attributes patched one by one: `gitops.git` 44 times, `beads.bd` 18 times, `gitops.merge_into` 10 times and `gitops._move_branch` 7 times. No in-process fake of the tracker or of git exists, and nothing checks that a patched stand-in behaves like the real call.

**No saving is claimed.** The change adds two contract-test files that start the fake `bd` and `git`. It does not claim to make the suite faster; the Workflow follow-up measures the added test time.

## Decision

### Decision 1: The ports are completed from today's operations, in today's shapes

`Tracker` (one database per instance):

- reads: `get(id) -> Issue | None`, `get_many(ids) -> Sequence[Issue]`, `ready()`, `open()`, `all(label: str | None = None, limit: int = 0)`, `memories() -> Mapping[str, str]`;
- writes: `create(title, description, *, type, parent, labels, priority, metadata) -> str`, `claim(id) -> str | None` (the holder when another agent holds it), `set_status`, `reopen`, `set_assignee`, `add_label`, `remove_label`, `set_metadata`, `unset_metadata`, `comment`, `append_notes`, `set_title`, `set_priority`, `set_parent`, `add_dependency(blocked, blocker, type) -> bool`, `close(id, reason)`.

`Vcs` (one repo per instance):

- `resolve(rev, *, at: Path | None = None) -> str | None` (the old `head`; `at` is a worktree, default the repo);
- `is_ancestor(old, new) -> bool`; `checkouts(branch) -> tuple[Path, ...]`, which raises `VcsError` when the worktree registry cannot be read, as `checkouts_of` raises today;
- `worktree(path, branch, base) -> Path`: reuse an existing folder; otherwise prune, then add the branch, or create it from `refs/heads/<base>`;
- `update_ref(ref, new, old: str | None, message="") -> bool`: compare-and-swap; `old=None` creates and never overwrites; `delete_ref(ref) -> None`;
- `move_branch(target, new, old, *, allowed, message="") -> MoveOutcome` and `merge_into(source, target, *, allowed, trailers=()) -> MergeOutcome`.

The stub field `conflicts` is dropped: `merge_into` never merges content, it refuses when the target is not an ancestor (precondition `ensure_base`). Both Protocols are `runtime_checkable`. Issue rows stay `Mapping[str, object]`; typed issues belong to the record work (C1–C3).

### Decision 2: `beads.py` stays the implementation; the adapter wraps it

`adapters/beads.py` has `BeadsTracker(db)`, each method one call of a `beads.py` function, and `tracker(db) -> BeadsTracker`. The operations without a named function today (`get_many`, `all` by label or limit, `reopen`, `set_assignee`, `memories`) become functions of `beads.py`, so the adapter never builds `bd` arguments itself and the pass cache, counting and lock apply to them. The twelve raw calls move to the adapter, each with its arguments and error handling unchanged (`check=False` sites keep tolerating a failure). No module other than `beads.py` calls `beads.bd`.

### Decision 3: The branch mover moves into the git adapter

`adapters/git.py` has `GitVcs(db)` and `vcs(db) -> GitVcs`. The code of `_move_branch`, `_merge_into_locked`, `merge_into`, `_branch_lock` and `checkouts_of` moves there unchanged in its git arguments, refusals, kinds and messages, and is removed from `gitops.py`.

- `gitops.worktree` keeps naming the branch and recording it, and calls `vcs(db).worktree(...)` for the git part.
- `keep_replanned` uses `update_ref(ref, sha, None)`; `prune_replanned` uses `delete_ref`.
- `gitops._head` becomes a call of `resolve`, so one implementation remains and its 28 callers and their patches keep working.
- The 9 call sites read `outcome.ok`, `outcome.kind` and `outcome.why` instead of unpacking a tuple.
- `movable` and `release_movable` stay in `gitops.py`: they are policy, passed in as `allowed`.
- `adapters/git.py` imports only `core`, `ports`, `config` and `util` at module level, so `gitops` can import it without a cycle.

This is the "one mover" of ADR-0019 Decision 1 and its amendment (`beads-orch-19lt`) in a new place. What it does is unchanged: compare-and-swap `update-ref` when no checkout has the target, `merge --ff-only` in the one clean checkout, the required `allowed` predicate, kind `refused` for any other target, no force, no retry.

### Decision 4: In-memory fakes beside the fake `bd`

`tests/fakes/tracker.py` has `MemoryTracker`: a dict of issues with status, labels, metadata, notes, comments, dependencies and claims, with ids `<prefix>-<n>` and children `<parent>.<n>`. `tests/fakes/vcs.py` has `MemoryVcs`: commits with parents, a ref map, a checkout map with a dirty flag, and worktree paths under a given root without touching git. Both follow the semantics the contract tests fix (Decision 5), not their own. The fake `bd` binary stays: it is what the Beads adapter runs against.

### Decision 5: Contract tests are one suite per port, parametrized over both

`tests/integration/test_contract_tracker.py` runs each case against `BeadsTracker` over the fake `bd` (the workspace fixture) and against `MemoryTracker`. `tests/integration/test_contract_vcs.py` runs each case against `GitVcs` over a temporary git repo and against `MemoryVcs`. A case states behaviour only through the port. Each suite also checks that the fake and the adapter are instances of the `runtime_checkable` Protocol and that each public method's `inspect.signature` equals the Protocol's. The suites are integration tier because one parameter starts processes (ADR-0020).

### Decision 6: Boundary checks in the gate

`tests/unit/test_port_boundaries.py` parses every module of `src/beads_orch` with `ast` and fails when:

- a module other than `beads.py` calls `bd` imported from `beads`, or `beads.bd`;
- a module other than `adapters/git.py` passes the string `update-ref` or `commit-tree` to a call;
- any module defines or imports `merge_into` or `_move_branch` other than as a `GitVcs` method.

## Rejected alternatives

- **Keeping the five-method Tracker stub and adding methods only as callers need them** (Decision 1). The fakes and contract tests would cover only a part, and every later step would extend three files and the contract at once.
- **A generic `run(*args)` on the tracker** (Decision 1). It is the raw `bd` call this change removes.
- **Moving `beads.py` into the adapter** (Decision 2). 33 test files patch `beads` attributes; moving the module without its callers breaks them (architecture-target "Layers"). It moves when its callers do.
- **The git adapter wrapping `gitops.merge_into`** (Decision 3). ADR-0019 wants one mover; a wrapper leaves the security-critical code in a 4632-line legacy module and gives later steps two names for it.
- **Moving all `git` calls of `gitops.py`** (Decision 3). That is most of the module, far beyond one change; the detached worktrees and gate paths move with their callers.
- **The fake `bd` as the only fake** (Decision 4). Every test that uses it starts processes, and a unit test of a service needs a fake without processes (the gain `beads-orch-6y3y` asked for).
- **`unittest.mock` stand-ins** (Decision 4). They check calls, not behaviour, which is what the module patches do today.
- **Separate tests per implementation** (Decision 5). They drift, which is what contract tests prevent.
- **A review rule without a test** (Decision 6). The single-mover rule is REQ-101; it needs a check that a later edit cannot slip past.

## Invariants

- **No push; branch moves only through `merge_into` and the mover.** Kept. The mover moves into `adapters/git.py` with its compare-and-swap, the clean-checkout fast-forward, the required `allowed` predicate and the refusal of any other target. Decision 6 makes it the only module that writes branch refs. No push is added; `push_review_branch` (ADR-0090) is untouched. REQ-101, AGENTS.md, the threat model and the DFD name the new place.
- **A plugin hook never stops the loop.** Untouched; no hook call moves.
- **Agent output is untrusted.** Unchanged. Issue rows from the tracker stay data; ids and labels go to `bd` as separate arguments as today. No ticket text reaches `git` except as today (branch names from `slug`).
- **Tests stay offline.** The contract tests use the fake `bd` and temporary git repos only.
- **Compatibility.** `orch.toml`, `state.json`, the Beads orch record and the result file are unchanged. Refusals, kinds, messages, journal lines and the order of `bd` calls stay as they are (ADR-0119 migration rule: feature parity).

## Consequences and risks

- **Tests that patch `gitops.merge_into` or `gitops._move_branch` (17 files)** move to `vcs` patched on the calling module or to `MemoryVcs`, and still assert the same refusals and moves. No test is weakened or removed.
- **Tests that patch `gitops.git` to fake the mover's git calls** patch `adapters.git.git` instead, because those calls now run there; unchanged in what they check.
- **The fakes drift from the adapters.** The contract suites run in every gate; a case added for the adapter runs against the fake too.
- **Import cycles** (`state` imports `beads`, `beads` imports `state` lazily). `adapters/beads.py` imports `beads` at module level, and legacy modules import `adapters.beads` inside the function where a cycle would close.
- **Added test time.** Two suites, a few dozen cases. The Workflow follow-up measures it; no saving is claimed.
- **Security.** The security-critical mover changes module, not behaviour. The documents that name `gitops.merge_into` or `gitops._move_branch` (REQ-101's wording, the threat model, the DFD, AGENTS.md) are updated in the same change; the security architect's sibling ticket indexes REQ-593 to REQ-598.

## Implementation guidance

The design's Decisions 1–6 are the contract. The following interface details are fixed here so the implementation tickets share them.

### `ports/vcs.py`

```python
class VcsError(RuntimeError):
    """The VCS could not answer (for example, the worktree registry is unreadable)."""


@dataclass(frozen=True)
class MoveOutcome:
    ok: bool
    kind: str  # "" when ok; else "refused", "env", "conflict" or "checkout"
    why: str  # "" when ok; else today's message of gitops._move_branch


@dataclass(frozen=True)
class MergeOutcome:
    ok: bool
    kind: str  # as MoveOutcome
    why: str  # today's message of gitops.merge_into
    commit: str | None = None  # the merge commit when ok, else None


@runtime_checkable
class Vcs(Protocol):
    def resolve(self, rev: str, *, at: Path | None = None) -> str | None: ...
    def is_ancestor(self, old: str, new: str) -> bool: ...
    def checkouts(self, branch: str) -> tuple[Path, ...]: ...  # raises VcsError
    def worktree(self, path: Path, branch: str, base: str) -> Path: ...
    def update_ref(self, ref: str, new: str, old: str | None, message: str = "") -> bool: ...
    def delete_ref(self, ref: str) -> None: ...
    def move_branch(
        self, target: str, new: str, old: str, *, allowed: Callable[[str], bool], message: str = ""
    ) -> MoveOutcome: ...
    def merge_into(
        self,
        source: str,
        target: str,
        *,
        allowed: Callable[[str], bool],
        trailers: tuple[str, ...] = (),
    ) -> MergeOutcome: ...
```

- `VcsError` subclasses `RuntimeError`, so callers that catch `RuntimeError` from `checkouts_of` today keep working.
- `MoveOutcome` and `MergeOutcome` are frozen dataclasses; `kind` is exactly one of `""`, `"refused"`, `"env"`, `"conflict"`, `"checkout"`. `ok` is true exactly when `kind == ""`.
- `GitVcs.move_branch(target, new, old, *, allowed, message="")` keeps the git arguments, kinds and messages of `gitops._move_branch`; its keyword `message` is today's `msg`.
- `GitVcs.merge_into(source, target, *, allowed, trailers=())` keeps the git arguments, kinds and messages of `gitops.merge_into` (trailer filtering, the branch lock around the locked body, the `refused` check first). `source` is today's `branch`.
- The `MergeOutcome.commit` of a successful merge is the commit `commit-tree` built.

### `ports/tracker.py`

`Tracker` gets the methods of Decision 1, `runtime_checkable`; `Issue = Mapping[str, object]` stays. Errors keep today's behaviour of the wrapped `beads.py` function.

### Modules and files

| File | Change |
|---|---|
| `src/beads_orch/ports/tracker.py`, `ports/vcs.py` | completed Protocols, `VcsError`, `MoveOutcome`, `MergeOutcome` |
| `src/beads_orch/adapters/beads.py` (new) | `BeadsTracker(db)`, `tracker(db)` |
| `src/beads_orch/adapters/git.py` (new) | `GitVcs(db)`, `vcs(db)`; the mover, `merge_into`, branch lock, checkouts, ref and worktree primitives |
| `src/beads_orch/beads.py` | new named functions for `get_many`, `all` by label/limit, `reopen`, `set_assignee`, `memories` |
| `src/beads_orch/gitops.py` | `merge_into`, `_move_branch`, `_merge_into_locked`, `_branch_lock`, `checkouts_of` removed; callers use `vcs(db)`; `_head` delegates to `resolve` |
| `src/beads_orch/pipeline.py` | release merges and moves call `vcs(db)` |
| `agents.py`, `approval.py`, `cli.py`, `decisions.py`, `doctor.py`, `graph.py`, `state.py` | raw `bd` calls through `tracker(db)` |
| `tests/fakes/tracker.py`, `tests/fakes/vcs.py` (new) | `MemoryTracker`, `MemoryVcs` |
| `tests/integration/test_contract_tracker.py`, `test_contract_vcs.py` (new) | contract suites (REQ-598) |
| `tests/unit/test_port_boundaries.py` (new) | AST boundary check (REQ-594, REQ-596) |
| `docs/architecture.md`, `docs/architecture-target.md`, `docs/extending.md`, `AGENTS.md`, security documents | module map, merge section, P1 done, ports and fakes, the mover's new name |

`docs/architecture.md` gets rows for `adapters/beads.py` and `adapters/git.py`; their layer is `adapters` in `docs/architecture-target.md` and `tests/unit/test_import_boundaries.py`.

### Error paths

- `checkouts` raises `VcsError`; `move_branch` turns it into `MoveOutcome(False, "env", str(e))` as `_move_branch` does today.
- A target that `allowed` rejects gives kind `"refused"` with today's message, before any git call.
- `update_ref` with `old=None` on an existing ref returns `False` and writes nothing; `delete_ref` of a missing ref is not an error (`prune_replanned` runs `update-ref -d` with `check=False` today).

## Migration

No `orch.toml` key, state field, CLI command, hook event, label, metadata key, result-file field, log line or dependency is added or changed. Workspaces need no action. Rollback: revert the change; no stored data changed.
