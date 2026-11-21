"""In-memory Vcs with commit ancestry, refs and checkout state; never starts a process."""

from __future__ import annotations

import shutil
import tempfile
import threading
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path

from beads_orch.ports.vcs import AutoMerge, MergeOutcome, MoveOutcome, SyncOutcome


class MemoryVcs:
    """An offline repository rooted at `root`, with explicit setup maps for tests."""

    def __init__(self, root: Path):
        self.root = root
        self.db = "db"
        self.commits: dict[str, tuple[str, ...]] = {}
        self.refs: dict[str, str] = {}
        self.checkout_map: dict[Path, tuple[str, bool]] = {}
        self._locks: dict[str, threading.Lock] = {}
        self.conflicting: set[str] = set()  # target tips whose merge into a checkout conflicts
        self.merge_commits: dict[tuple[str, str], str] = {}  # (tip, target) -> merge commit
        self.auto_merges: dict[tuple[str, str], AutoMerge | None] = {}  # (ours, theirs)
        self.detached_opened = 0
        self.detached_closed = 0

    def commit(self, *parents: str) -> str:
        commit = f"{len(self.commits) + 1:040x}"
        self.commits[commit] = parents
        return commit

    def resolve(self, rev: str, *, at: Path | None = None) -> str | None:
        if rev == "HEAD":
            checkout = self.checkout_map.get(at if at is not None else self.root)
            return self.resolve(checkout[0]) if checkout else None
        return self.refs.get(
            rev, self.refs.get(f"refs/heads/{rev}", rev if rev in self.commits else None)
        )

    def head(self, rev: str = "HEAD", *, at: Path | None = None) -> str:
        return self.resolve(rev, at=at) or ""

    def sync(self, checkout: Path, target: str) -> SyncOutcome:
        """Make the checkout's branch contain `target` (as `gitops.ensure_base`)."""
        name, dirty = self.checkout_map[checkout]
        tip, cur = self.resolve(target), self.resolve(name)
        assert tip is not None and cur is not None
        if self.is_ancestor(tip, cur):
            return SyncOutcome("ok")
        if dirty or tip in self.conflicting:
            return SyncOutcome("conflict", ("tracked",))
        self.refs[f"refs/heads/{name}"] = self.commit(cur, tip)
        return SyncOutcome("merged")

    def is_ancestor(self, old: str, new: str) -> bool:
        old_id, new_id = self.resolve(old), self.resolve(new)
        if old_id is None or new_id is None:
            return False
        pending = [new_id]
        seen = set()
        while pending:
            commit = pending.pop()
            if commit == old_id:
                return True
            if commit not in seen:
                seen.add(commit)
                pending.extend(self.commits[commit])
        return False

    def base_merge_on(self, head: str, accepted: frozenset[str] | set[str], target: str) -> bool:
        head_id, tip = self.resolve(head), self.resolve(f"refs/heads/{target}")
        if head_id is None or tip is None or head_id not in self.commits:
            return False
        parents = self.commits[head_id]
        if any(self.is_ancestor(a, head_id) for a in accepted) and self.is_ancestor(head_id, tip):
            return True
        return (
            len(parents) == 2
            and parents[0] in accepted
            and self.is_ancestor(parents[1], tip)
        )

    def merge_commit_of(self, tip: str, target: str) -> str | None:
        tip_id = self.resolve(tip)
        return self.merge_commits.get((tip_id or tip, target))

    def auto_merge(self, ours: str, theirs: str) -> AutoMerge | None:
        return self.auto_merges.get((ours, theirs))

    def checkouts(self, branch: str) -> tuple[Path, ...]:
        return tuple(path for path, (name, _) in self.checkout_map.items() if name == branch)

    def worktree(self, path: Path, branch: str, base: str) -> Path:
        if path not in self.checkout_map:
            ref = f"refs/heads/{branch}"
            if ref not in self.refs:
                commit = self.resolve(base)
                if commit is None:
                    raise RuntimeError(f"Branch {base} not found in {self.db}.")
                self.refs[ref] = commit
            self.checkout_map[path] = branch, False
        return path

    def detached(self, branch: str, *, unique: bool = False) -> AbstractContextManager[Path]:
        return self._detached(branch)

    @contextmanager
    def _detached(self, branch: str) -> Iterator[Path]:
        """A temporary directory registered in `checkout_map` at the tip of `branch`."""
        tip = self.resolve(branch)
        if tip is None:
            raise RuntimeError(f"Branch {branch} not found in {self.db}.")
        path = Path(tempfile.mkdtemp(prefix="detached-"))
        self.detached_opened += 1
        self.checkout_map[path] = tip, False  # the commit id: a detached HEAD
        try:
            yield path
        finally:
            self.checkout_map.pop(path, None)
            shutil.rmtree(path, ignore_errors=True)
            self.detached_closed += 1

    def update_ref(self, ref: str, new: str, old: str | None, message: str = "") -> bool:
        if self.refs.get(ref) != old or new not in self.commits:
            return False
        self.refs[ref] = new
        return True

    def delete_ref(self, ref: str) -> None:
        self.refs.pop(ref, None)

    def move_branch(
        self, target: str, new: str, old: str, *, allowed: Callable[[str], bool], message: str = ""
    ) -> MoveOutcome:
        if not target or not allowed(target):
            return MoveOutcome(
                False, "refused", f"{target} is not a branch orch may move in {self.db}."
            )
        paths = self.checkouts(target)
        if len(paths) > 1:
            joined = ", ".join(str(path) for path in paths)
            return MoveOutcome(
                False,
                "checkout",
                f"{target} is checked out in more than one working copy: {joined}.",
            )
        if paths and self.checkout_map[paths[0]][1]:
            return MoveOutcome(
                False, "checkout", f"{paths[0]} has {target} checked out with uncommitted changes."
            )
        ref = f"refs/heads/{target}"
        if paths:
            # Git's checkout path uses ff-only, then verifies the resulting ref.
            current = self.refs.get(ref)
            if current is not None and self.is_ancestor(current, new):
                self.refs[ref] = new
                return MoveOutcome(True, "", "")
            return MoveOutcome(
                False,
                "checkout",
                f"Fast-forward of {paths[0]} to the merge failed: fatal: Not possible to fast-forward, aborting.\n",
            )
        # The mover preserves Git's `update-ref -m` call, including its rejection of
        # an empty reflog message. The separate update_ref primitive omits an empty -m.
        if not message or not self.update_ref(ref, new, old, message):
            return MoveOutcome(
                False,
                "conflict",
                f"target moved: {target} changed from {old[:12]} while moving to {new[:12]}",
            )
        return MoveOutcome(True, "", "")

    def merge_into(
        self,
        source: str,
        target: str,
        *,
        allowed: Callable[[str], bool],
        trailers: tuple[str, ...] = (),
    ) -> MergeOutcome:
        with self._locks.setdefault(target, threading.Lock()):
            if not target or not allowed(target):
                return MergeOutcome(
                    False, "refused", f"{target} is not a branch orch may move in {self.db}."
                )
            for branch in (target, source):
                if self.resolve(branch) is None:
                    return MergeOutcome(False, "env", f"Branch {branch} not found in {self.db}.")
            old, head = self.resolve(target), self.resolve(source)
            assert old is not None and head is not None
            if not self.is_ancestor(old, head):
                return MergeOutcome(
                    False,
                    "conflict",
                    f"target moved: {target} is at {old[:12]}, which {source} does not contain",
                )
            commit = self.commit(old, head)
            out = self.move_branch(
                target, commit, old, allowed=allowed, message=f"orch: merge {source}"
            )
            return MergeOutcome(out.ok, out.kind, out.why, commit if out.ok else None)


def merge_into(db, branch, target, *, allowed, trailers=()):
    """Merge through the Vcs of `gitops` as a (ok, kind, why) tuple (the removed gitops mover)."""
    from beads_orch.app import gitops

    out = gitops.vcs(db).merge_into(branch, target, allowed=allowed, trailers=trailers)
    return out.ok, out.kind, out.why


def move_branch(db, target, new, old, *, allowed, msg=""):
    """Move a branch through the Vcs of `gitops` as a (ok, kind, why) tuple."""
    from beads_orch.app import gitops

    out = gitops.vcs(db).move_branch(target, new, old, allowed=allowed, message=msg)
    return out.ok, out.kind, out.why


def checkouts_of(db, target):
    from beads_orch.app import gitops

    return list(gitops.vcs(db).checkouts(target))
