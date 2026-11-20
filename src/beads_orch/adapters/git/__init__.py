"""Git implementation of the Vcs port and the single branch mover (ADR-0019)."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path

from ...platform.config import C, _bad_chars, repo_path
from ...platform.util import git, log, sh
from ...ports.vcs import AutoMerge, MergeOutcome, MoveOutcome, SyncOutcome, VcsError


def ref_dir(db: str) -> Path:
    """Directory for ref-only git calls: the git dir, so the main checkout is never a cwd."""
    git_dir = Path(repo_path(db)) / ".git"
    return git_dir if git_dir.is_dir() else Path(repo_path(db))


_branch_locks: dict[tuple[str, str], threading.Lock] = {}
_branch_locks_guard = threading.Lock()


class GitVcs:
    """Version control of the configured repository."""

    def __init__(self, db: str) -> None:
        self.db = db

    def resolve(self, rev: str, *, at: Path | None = None) -> str | None:
        try:
            r = sh(
                ["git", "rev-parse", rev],
                cwd=at if at is not None else repo_path(self.db),
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return r.stdout.strip() if not r.returncode else None

    def head(self, rev: str = "HEAD", *, at: Path | None = None) -> str:
        from . import ops

        return ops._head(at or ref_dir(self.db), rev)

    def sync(self, checkout: Path, target: str) -> SyncOutcome:
        from . import ops

        state, paths = ops.ensure_base(self.db, checkout, base=target)
        return SyncOutcome(state, tuple(paths))

    def is_ancestor(self, old: str, new: str) -> bool:
        return (
            git(
                "merge-base", "--is-ancestor", old, new, cwd=ref_dir(self.db), check=False
            ).returncode
            == 0
        )

    def base_merge_on(self, head: str, accepted: frozenset[str] | set[str], target: str) -> bool:
        from . import ops

        return ops._base_merge_on(ref_dir(self.db), head, set(accepted), target)

    def merge_commit_of(self, tip: str, target: str) -> str | None:
        try:
            r = git(
                "rev-list", "--merges", "--parents", "--ancestry-path",
                f"{tip}..refs/heads/{target}",
                cwd=repo_path(self.db), check=False,
            )  # fmt: skip
        except (OSError, subprocess.SubprocessError):
            return None
        if r.returncode:
            return None
        for line in r.stdout.splitlines():
            ids = line.split()
            if tip in ids[2:]:  # a non-first parent
                return ids[0]
        return None

    def _automerge_worktree(self, ours: str) -> Path:
        root = C.wt_root / self.db
        name = re.sub(r"[^A-Za-z0-9._-]+", "-", ours.removeprefix("refs/heads/")).strip("-.") or "x"
        path = root / f"_automerge-{name}"
        if not path.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"Automerge worktree escapes {root}: {path}")
        return path

    def auto_merge(self, ours: str, theirs: str) -> AutoMerge | None:
        from . import ops

        rp = repo_path(self.db)
        try:
            path = self._automerge_worktree(ours)
        except ValueError:
            return None
        try:
            if path.exists():
                git("worktree", "remove", "--force", str(path), cwd=rp, check=False)
                shutil.rmtree(path, ignore_errors=True)
            git("worktree", "prune", cwd=rp, check=False)
            path.parent.mkdir(parents=True, exist_ok=True)
            git("worktree", "add", "--detach", str(path), ours, cwd=rp)
            # the review needs the merge with conflict markers left in the files
            state, paths = ops.merge_base_into(path, theirs, no_commit=True, keep_conflict=True)
            if state != "merged" and not paths:
                return None  # a failure other than a conflict
            git("add", "-A", cwd=path)
            return AutoMerge(git("write-tree", cwd=path).stdout.strip(), tuple(paths))
        except (OSError, subprocess.SubprocessError):
            return None
        finally:
            git("worktree", "remove", "--force", str(path), cwd=rp, check=False)
            shutil.rmtree(path, ignore_errors=True)
            git("worktree", "prune", cwd=rp, check=False)

    def checkouts(self, branch: str) -> tuple[Path, ...]:
        """Find target checkouts from Git's worktree registry, never from directory guesses."""
        db, target = self.db, branch
        r = git("worktree", "list", "--porcelain", "-z", cwd=repo_path(db), check=False)
        if r.returncode:
            raise VcsError(f"git worktree list failed: {r.stderr[-300:]}")
        paths: list[Path] = []
        for block in r.stdout.split("\0\0"):
            lines = block.split("\0")
            if "bare" in lines or "detached" in lines:
                continue
            if f"branch refs/heads/{target}" in lines:
                paths.extend(Path(line[9:]) for line in lines if line.startswith("worktree "))
        return tuple(paths)

    def worktree(self, path: Path, branch: str, base: str) -> Path:
        rp = repo_path(self.db)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            git("worktree", "prune", cwd=rp, check=False)
            if git("rev-parse", "--verify", "--quiet", branch, cwd=rp, check=False).returncode == 0:
                git("worktree", "add", str(path), branch, cwd=rp)
            else:
                git("worktree", "add", "-b", branch, str(path), f"refs/heads/{base}", cwd=rp)
        return path

    def detached(self, branch: str, *, unique: bool = False) -> AbstractContextManager[Path]:
        """A temporary detached checkout at the tip of `branch`, removed on exit (also on error).

        With `unique` the checkout has its own fresh path and only that path is removed, so
        overlapping callers never touch each other's checkout (beads-orch-5i2t6)."""
        return self._detached(branch, unique)

    @contextmanager
    def _detached(self, branch: str, unique: bool = False) -> Iterator[Path]:
        from . import ops

        rp = repo_path(self.db)
        p = ops._change_worktree(self.db, branch)
        if unique:
            p.parent.mkdir(parents=True, exist_ok=True)
            p = Path(tempfile.mkdtemp(prefix="_probe-", dir=p.parent))
        try:
            if p.exists() and not unique:
                git("worktree", "remove", "--force", str(p), cwd=rp, check=False)
                git("worktree", "prune", cwd=rp)
                shutil.rmtree(p, ignore_errors=True)
            p.parent.mkdir(parents=True, exist_ok=True)
            try:
                git("worktree", "add", "--detach", str(p), f"refs/heads/{branch}", cwd=rp)
            except BaseException:
                if unique:  # never registered, so only the directory we created is left
                    shutil.rmtree(p, ignore_errors=True)
                raise
            yield p
        finally:
            try:
                git("worktree", "remove", "--force", str(p), cwd=rp)
            except (OSError, subprocess.SubprocessError) as e:
                log(f"{self.db}: temporary worktree {p} not removed: {e}")

    def update_ref(self, ref: str, new: str, old: str | None, message: str = "") -> bool:
        return (
            git(
                "update-ref",
                *(("-m", message) if message else ()),
                ref,
                new,
                old if old is not None else "",
                cwd=ref_dir(self.db),
                check=False,
            ).returncode
            == 0
        )

    def delete_ref(self, ref: str) -> None:
        git("update-ref", "-d", ref, cwd=ref_dir(self.db), check=False)

    def move_branch(
        self, target: str, new: str, old: str, *, allowed: Callable[[str], bool], message: str = ""
    ) -> MoveOutcome:
        """Move a target by compare-and-swap or a clean checkout's fast-forward.

        The single mover (ADR-0019): it refuses, with kind "refused", any target `allowed` rejects
        (`movable`, `release_movable` or the release branch of one release)."""
        db, msg = self.db, message
        if not target or not allowed(target):
            return MoveOutcome(False, "refused", f"{target} is not a branch orch may move in {db}.")
        try:
            checkouts = self.checkouts(target)
        except RuntimeError as e:
            return MoveOutcome(False, "env", str(e))
        ref = f"refs/heads/{target}"
        moved = f"target moved: {target} changed from {old[:12]} while moving to {new[:12]}"
        if not checkouts:
            r = git("update-ref", "-m", msg, ref, new, old, cwd=ref_dir(db), check=False)
            if r.returncode:
                return MoveOutcome(False, "conflict", moved)
        elif len(checkouts) > 1:
            paths = ", ".join(str(path) for path in checkouts)
            return MoveOutcome(
                False,
                "checkout",
                f"{target} is checked out in more than one working copy: {paths}.",
            )
        else:
            path = checkouts[0]
            if not path.is_dir():
                return MoveOutcome(
                    False,
                    "checkout",
                    f"{path} has {target} checked out but does not exist; run git worktree prune.",
                )
            r = git("status", "--porcelain", "--untracked-files=no", cwd=path, check=False)
            if r.returncode:
                return MoveOutcome(False, "env", f"git status failed: {r.stderr[-300:]}")
            if r.stdout.strip():
                return MoveOutcome(
                    False, "checkout", f"{path} has {target} checked out with uncommitted changes."
                )
            r = git("merge", "--ff-only", new, cwd=path, check=False)
            if r.returncode:
                return MoveOutcome(
                    False,
                    "checkout",
                    f"Fast-forward of {path} to the merge failed: {r.stderr[-300:]}",
                )
            r = git("rev-parse", ref, cwd=ref_dir(db), check=False)
            if r.returncode or r.stdout.strip() != new:
                return MoveOutcome(False, "conflict", moved)
        return MoveOutcome(True, "", "")

    def merge_into(
        self,
        source: str,
        target: str,
        *,
        allowed: Callable[[str], bool],
        trailers: tuple[str, ...] = (),
    ) -> MergeOutcome:
        """Build a merge without a working copy; return its outcome and commit.

        Precondition: ensure_base against target returned "ok" or "merged".
        `trailers` are appended to the message after one blank line; a malformed one is dropped.
        `allowed` says which targets may be moved; any other target is refused (kind "refused").
        """
        branch = source
        kept = [t for t in trailers if isinstance(t, str) and t and not _bad_chars(t)]
        if len(kept) != len(trailers):
            log(f"{branch}: dropped a malformed merge trailer")
        with self._branch_lock(target):
            return self._merge_into_locked(branch, target, kept, allowed)

    def _branch_lock(self, branch: str) -> threading.Lock:
        """In-process lock of one (repo, branch); innermost, never held while taking another lock.

        It only orders threads of this process; the compare-and-swap of `_move_branch` still guards
        against moves by other processes."""
        db = self.db
        key = (str(repo_path(db)), branch)
        with _branch_locks_guard:
            return _branch_locks.setdefault(key, threading.Lock())

    def _merge_into_locked(
        self, branch: str, target: str, kept: list[str], allowed: Callable[[str], bool]
    ) -> MergeOutcome:
        db = self.db
        if not target or not allowed(target):
            return MergeOutcome(
                False, "refused", f"{target} is not a branch orch may move in {db}."
            )
        rp = ref_dir(db)
        commits = []
        for name in (target, branch):
            r = git("rev-parse", "--verify", f"refs/heads/{name}^{{commit}}", cwd=rp, check=False)
            if r.returncode:
                return MergeOutcome(False, "env", f"Branch {name} not found in {db}.")
            commits.append(r.stdout.strip())
        old, head = commits
        if git("merge-base", "--is-ancestor", old, head, cwd=rp, check=False).returncode:
            return MergeOutcome(
                False,
                "conflict",
                f"target moved: {target} is at {old[:12]}, which {branch} does not contain",
            )
        tree = git("rev-parse", f"{head}^{{tree}}", cwd=rp).stdout.strip()
        r = git(
            "commit-tree",
            tree,
            "-p",
            old,
            "-p",
            head,
            "-m",
            f"Merge branch '{branch}' into {target}",
            *(("-m", "\n".join(kept)) if kept else ()),
            cwd=rp,
            check=False,
        )
        if r.returncode:
            return MergeOutcome(False, "env", f"git commit-tree failed: {r.stderr[-300:]}")
        commit = r.stdout.strip()
        out = self.move_branch(
            target, commit, old, allowed=allowed, message=f"orch: merge {branch}"
        )
        return MergeOutcome(out.ok, out.kind, out.why, commit if out.ok else None)


def vcs(db: str) -> GitVcs:
    """Return the Vcs adapter for one configured repository."""
    return GitVcs(db)
