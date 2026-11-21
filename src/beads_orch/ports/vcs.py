"""The Vcs port: branches, worktrees and merges."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable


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


@dataclass(frozen=True)
class SyncOutcome:
    # "ok", "merged" or "conflict" (states of gitops.ensure_base); the integration sync of a
    # change record (gitops.sync_integration) may also give "retry"
    state: str
    paths: tuple[str, ...] = ()  # the unmerged or blocking paths on a conflict


@dataclass(frozen=True)
class AutoMerge:
    tree: str  # the tree id of git's automatic merge, conflict markers left in the files
    paths: tuple[str, ...] = ()  # the conflicted paths


@runtime_checkable
class Vcs(Protocol):
    def resolve(self, rev: str, *, at: Path | None = None) -> str | None: ...
    def is_ancestor(self, old: str, new: str) -> bool: ...
    def base_merge_on(self, head: str, accepted: frozenset[str] | set[str], target: str) -> bool:
        """True only when `head` is orch's own base merge onto a decided head (REQ-130 a).

        That is (a) a commit with exactly two parents whose first parent is in `accepted` and
        whose second parent is an ancestor of `refs/heads/<target>`, or (b) a commit that has an
        accepted tip as ancestor and is itself an ancestor of the target (a fast-forward with no
        own commit). Fails closed: any error gives False.
        """
        ...

    def merge_commit_of(self, tip: str, target: str) -> str | None:
        """The merge commit on `target` that merged `tip` as a non-first parent, else None.

        `tip` is a commit id. Fails closed: any error gives None.
        """
        ...

    def auto_merge(self, ours: str, theirs: str) -> AutoMerge | None:
        """Git's automatic merge of `theirs` into `ours` as a tree id plus conflicted paths.

        Runs in a temporary worktree confined to the repo's worktree root; moves no ref and
        removes the worktree in a `finally`. None on any git failure.
        """
        ...

    def head(self, rev: str = "HEAD", *, at: Path | None = None) -> str: ...  # "" on failure
    def sync(self, checkout: Path, target: str) -> SyncOutcome: ...
    def checkouts(self, branch: str) -> tuple[Path, ...]: ...  # raises VcsError
    def worktree(self, path: Path, branch: str, base: str) -> Path: ...
    def detached(self, branch: str, *, unique: bool = False) -> AbstractContextManager[Path]:
        """A temporary detached checkout at the tip of `branch`, removed on exit (also on error).

        `unique`: a fresh own path; only that checkout is removed, so callers may overlap."""
        ...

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
