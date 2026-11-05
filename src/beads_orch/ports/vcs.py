"""The Vcs port: branches, worktrees and merges (git today)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class MergeOutcome:
    """The result of `Vcs.merge_into`: the new commit, or the conflicting paths."""

    commit: str | None
    conflicts: tuple[str, ...] = ()


class Vcs(Protocol):
    """Version control of one repo. orch never pushes through this port (ADR-0090 aside)."""

    def head(self, ref: str) -> str | None:
        """Return the commit a ref points to, or None when it does not exist."""
        ...

    def worktree(self, branch: str, base: str) -> Path:
        """Return a worktree of `branch`, creating the branch from `base` when it is missing."""
        ...

    def update_ref(self, ref: str, new: str, old: str) -> bool:
        """Move `ref` from `old` to `new` (compare-and-swap); False when `ref` moved meanwhile."""
        ...

    def merge_into(self, source: str, target: str, message: str) -> MergeOutcome:
        """Merge `source` into `target` without a checkout orch does not own (ADR-0019)."""
        ...
