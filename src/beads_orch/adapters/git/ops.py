"""Git mechanics of orch: worktrees, base merges, commits, tags, replan refs, review pushes.

Moved from `gitops` in legacy-dissolution P2-7; the orchestration is `app/gitops.py`.
"""

from __future__ import annotations

import bisect
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...core import dispatch
from ...core.text import OID_RE, one_line
from ...platform.config import (
    BRANCH_RE,
    C,
    all_dbs,
    base_of,
    is_system_level,
    repo_path,
)
from ...platform.util import git, log, sh
from . import vcs

RESULT_NAME = ".orch-result.json"  # always in the agent's working directory


def ensure_excludes() -> None:
    """Keep the agents' result file out of every repo (info/exclude covers all worktrees)."""
    for db in C.repos:
        common = git("rev-parse", "--git-common-dir", cwd=repo_path(db)).stdout.strip()
        exc = (repo_path(db) / common).resolve() / "info" / "exclude"
        exc.parent.mkdir(parents=True, exist_ok=True)
        text = exc.read_text(encoding="utf-8") if exc.exists() else ""
        if RESULT_NAME not in text.split():
            sep = "\n" if text and not text.endswith("\n") else ""
            exc.write_text(text + sep + RESULT_NAME + "\n", encoding="utf-8")


def wt_path(db: str, tid: str) -> Path:
    return C.wt_root / db / tid


def is_clean(path: str | Path) -> bool:
    return not git("status", "--porcelain", cwd=path).stdout.strip()


_MERGE_C = ("-c", "core.hooksPath=/dev/null", "-c", "rerere.enabled=false")


def dirty_paths(path: str | Path) -> list[str]:
    """Paths with staged or unstaged changes to tracked files, in porcelain order.

    Untracked files do not count: gate artifacts are left in a ticket worktree (the merge gate
    must still see the base), and git itself refuses a merge that would overwrite one."""
    out = git("status", "--porcelain", "-z", "--untracked-files=no", cwd=path).stdout
    return [e[3:] for e in out.split("\0") if len(e) > 3]


def merge_base_into(
    path: str | Path,
    ref: str,
    *,
    msg: str | None = None,
    no_commit: bool = False,
    keep_conflict: bool = False,
) -> tuple[str, list[str]]:
    """The one way orch merges a base ref into the checkout at `path`: (outcome, paths).

    Outcomes: "dirty" (tracked files have uncommitted changes: nothing is merged and nothing is
    touched; paths are the dirty paths), "merged" (paths empty), "conflict" (paths are the
    unmerged ones; the merge is aborted when MERGE_HEAD exists, unless `keep_conflict` leaves it
    for the caller).

    Fixed options: the repo's hooks are off (`core.hooksPath=/dev/null`, so no repo code runs in
    orch's merges) and rerere is off (no recorded resolution is replayed, no rr-cache written).
    `msg` sets the merge message, otherwise `--no-edit`. `no_commit` stops before the commit
    (`--no-ff`)."""
    dirty = dirty_paths(path)
    if dirty:
        return "dirty", dirty
    args = ["merge", "--no-edit"]
    if msg is not None:
        args += ["-m", msg]
    if no_commit:
        args += ["--no-commit", "--no-ff"]
    if git(*_MERGE_C, *args, ref, cwd=path, check=False).returncode == 0:
        return "merged", []
    paths = unmerged_paths(path)
    if not keep_conflict:
        has_head = git("rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=path, check=False)
        if has_head.returncode == 0:
            git("merge", "--abort", cwd=path, check=False)
    return "conflict", paths


def update_checkout(path: str | Path, ref: str) -> str:
    """Bring the existing checkout at `path` up to `ref`, without removing anything.

    Returns "" when the checkout is current: `ref` is an ancestor of HEAD, or `merge_base_into`
    merged `ref` (a fast-forward when HEAD has no own commits, a merge commit otherwise).
    Otherwise returns a one-line reason and leaves the checkout as it was:
    "<ref> does not exist", "no HEAD", "dirty: <up to 5 paths>" (tracked changes),
    "conflict: <up to 5 paths>" (merge aborted, unmerged paths exist), "merge refused: ..."
    (git refused the merge without a conflict, e.g. an untracked file would be overwritten),
    "git merge-base failed: <stderr>", or the text of an OSError/SubprocessError. Never raises
    for a git failure. Never removes a worktree or a branch, never resets or cleans; the merge
    runs through `merge_base_into` (hooks and rerere off)."""
    try:
        if git("rev-parse", "--verify", "--quiet", ref, cwd=path, check=False).returncode:
            return f"{one_line(ref)} does not exist"
        if git("rev-parse", "--verify", "--quiet", "HEAD", cwd=path, check=False).returncode:
            return "no HEAD"
        anc = git("merge-base", "--is-ancestor", ref, "HEAD", cwd=path, check=False)
        if anc.returncode == 0:
            return ""
        if anc.returncode != 1:
            return f"git merge-base failed: {one_line(anc.stderr)}"
        state, paths = merge_base_into(path, ref)
        if state == "merged":
            return ""
        if state == "dirty":
            return "dirty: " + ", ".join(one_line(p) for p in paths[:5])
        if not paths:
            return "merge refused: git created no merge (e.g. an untracked file is in the way)"
        return "conflict: " + ", ".join(one_line(p) for p in paths[:5])
    except (OSError, subprocess.SubprocessError) as exc:
        return one_line(exc) or type(exc).__name__


def sync_with_base(
    db: str, path: str, *, base: str | None = None, leave_conflict: bool = False
) -> bool | str:
    """Merge the base into a branch. True: merged, or skipped on a dirty worktree (the dispatch
    skip, decided here from the helper's "dirty" outcome); False: conflict, merge aborted;
    "conflict": conflict left in progress (leave_conflict only)."""
    state, _ = merge_base_into(
        path, f"refs/heads/{base or base_of(db)}", keep_conflict=leave_conflict
    )
    if state == "conflict":
        return "conflict" if leave_conflict else False
    return True


def unmerged_paths(path: str | Path) -> list[str]:
    """Paths with unresolved merge conflicts, in order, without duplicates; [] on failure."""
    r = git("diff", "--name-only", "-z", "--diff-filter=U", cwd=path, check=False)
    if r.returncode:
        return []
    return list(dict.fromkeys(p for p in r.stdout.split("\0") if p))


def unresolved_merge(path: str) -> list[str]:
    """Paths left unresolved after a merge: `ls-files -u` plus leftover conflict markers.

    The exit status of `git diff --check` is never read; only its marker lines count.
    """
    found: list[str] = []
    r = git("ls-files", "-u", "-z", cwd=path, check=False)
    for ln in r.stdout.split("\0"):
        if "\t" in ln:
            found.append(ln.split("\t", 1)[1])
    try:
        c = git("diff", "--check", "HEAD", cwd=path, check=False)
    except (OSError, subprocess.SubprocessError):
        return list(dict.fromkeys(found))
    found.extend(_marker_files(path, c.stdout))
    return list(dict.fromkeys(found))


_MARKER_LINE = re.compile(r":\d+: leftover conflict marker$", re.M)


def _marker_files(path: str, out: str) -> list[str]:
    """File names of the `leftover conflict marker` lines of `git diff --check` output.

    That output prints names unquoted, so a name may hold `:` or a newline, and it also prints
    the offending content lines (`+...`). Only lines ending in `:<n>: leftover conflict marker`
    count. The candidates are the names of `git diff --name-only -z HEAD`; a marker takes its
    longest candidate, and only when that call failed is the text before the marker's line
    number used as the name."""
    if "leftover conflict marker" not in out:
        return []
    names: set[str] | None
    try:
        r = git("diff", "--name-only", "-z", "HEAD", cwd=path, check=False)
        names = {n for n in r.stdout.split("\0") if n} if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        names = None
    starts = [0] + [m.end() for m in re.finditer(r"\n", out)]
    most = max((n.count("\n") for n in names), default=0) if names else 0
    lengths = {len(n) for n in names} if names else set()
    longest = max(lengths, default=0)
    files: list[str] = []
    for m in _MARKER_LINE.finditer(out):
        k = max(bisect.bisect_right(starts, m.start()) - 1, 0)  # index of the marker's line
        if names is None:
            files.append(out[starts[k] : m.start()])
            continue
        hit = None
        for back in range(min(most, k) + 1):  # more lines is a longer text: the last hit wins
            n = m.start() - starts[k - back]
            if n > longest:
                break  # no candidate is that long
            if n in lengths:
                cand = out[starts[k - back] : m.start()]
                if cand in names:
                    hit = cand
        if hit is not None:
            files.append(hit)
    return files


def ensure_base(db: str, path: str | Path, *, base: str | None = None) -> tuple[str, list[str]]:
    """("ok" | "merged" | "conflict", unmerged paths). Makes the branch contain the current base."""
    ref = f"refs/heads/{base or base_of(db)}"
    if git("merge-base", "--is-ancestor", ref, "HEAD", cwd=path, check=False).returncode == 0:
        return "ok", []
    state, paths = merge_base_into(path, ref)
    if state == "merged":
        return "merged", []
    # a dirty checkout is refused like a conflict: the dirty paths block the merge
    return "conflict", paths


def remove_worktree(db: str, tid: str, branch: str | None) -> None:
    rp = repo_path(db)
    git("worktree", "remove", "--force", str(wt_path(db, tid)), cwd=rp, check=False)
    if branch:
        git("branch", "-D", branch, cwd=rp, check=False)


REPLANNED_REFS = "refs/orch/replanned"


class KeepError(RuntimeError):
    """The tip of a replanned ticket's branch could not be kept; its branch must stay."""


def _err(r: subprocess.CompletedProcess) -> str:
    return (r.stderr or "").strip()


def replanned_refs(db: str, tid: str) -> list[tuple[str, str]]:
    """(ref, sha) of the kept tips of a replanned ticket, oldest first; never a branch or tag."""
    r = git(
        "for-each-ref",
        "--format=%(refname) %(objectname)",
        f"{REPLANNED_REFS}/{tid}/",
        cwd=ref_dir(db),
        check=False,
    )
    if r.returncode:
        raise KeepError(f"git for-each-ref of the kept tips of {tid} failed: {_err(r)}")
    rows = [line.split() for line in r.stdout.splitlines() if line.strip()]
    found = [(a, b) for a, b in rows if a.rsplit("/", 1)[1].isdigit()]
    return sorted(found, key=lambda x: int(x[0].rsplit("/", 1)[1]))


def keep_replanned(db: str, tid: str, branch: str | None, base: str | None = None) -> str | None:
    """Keep the tip of a replanned ticket's branch as `refs/orch/replanned/<tid>/<n>` (ADR-0058).

    Nothing is kept (None) when the branch is missing or has no commit over its base. The same
    tip is kept once. The ref is never pushed and is not a branch. Raises KeepError when git
    cannot show that nothing needs keeping or cannot write the ref."""
    if not branch:
        return None
    rd = ref_dir(db)
    tip = git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", cwd=rd, check=False)
    if tip.returncode == 1 and not tip.stdout.strip():
        return None  # --quiet: exit 1 is "no such branch"
    if tip.returncode or not tip.stdout.strip():
        raise KeepError(f"git rev-parse of {branch} failed: {(tip.stderr or '').strip()}")
    sha = tip.stdout.strip()
    over = git(
        "rev-list", "--count", f"refs/heads/{base or base_of(db)}..{sha}", cwd=rd, check=False
    )
    if over.returncode or not over.stdout.strip().isdigit():
        why = (over.stderr or "").strip()
        raise KeepError(f"git rev-list over the base of {branch} failed: {why}")
    if over.stdout.strip() == "0":
        return None
    kept = replanned_refs(db, tid)
    for name, kept_sha in kept:
        if kept_sha == sha:
            return name
    ref = f"{REPLANNED_REFS}/{tid}/{int(kept[-1][0].rsplit('/', 1)[1]) + 1 if kept else 1}"
    if not vcs(db).update_ref(ref, sha, "0" * len(sha)):  # never overwrites
        raise KeepError(f"git update-ref {ref} failed")
    return ref


def prune_replanned(db: str, tid: str) -> None:
    """Delete the kept tips of a ticket whose tree is merged."""
    try:
        refs = replanned_refs(db, tid)
    except KeepError:
        return  # unreadable refs stay
    for name, _ in refs:
        vcs(db).delete_ref(name)


def refresh_snapshot(dbs: Iterable[str], root: Path | None = None) -> list[Path]:
    root = C.snap if root is None else root
    root.mkdir(parents=True, exist_ok=True)
    for db in dbs:
        path, rp = root / db, repo_path(db)
        if not path.exists():
            git("worktree", "prune", cwd=rp, check=False)
            git("worktree", "add", "--detach", str(path), base_of(db), cwd=rp)
        else:
            git("checkout", "-f", "--detach", base_of(db), cwd=path)
            git("clean", "-fd", cwd=path)
    return [root / d for d in dbs]


def reference_dbs(rc: Mapping[str, Any], db: str) -> list[str]:
    """The repos whose snapshots a run of role config `rc` in `db` reads."""
    ref = rc.get("reference", "system")
    if ref == "all":
        return all_dbs()
    if ref == "system" and is_system_level(C.system) and db != C.system:
        return [C.system]
    return []


def reference_dirs(rc: Mapping[str, Any], db: str, root: Path | None = None) -> list[Path]:
    dbs = reference_dbs(rc, db)
    return refresh_snapshot(dbs, root) if dbs else []


# ------------------------------------------------------------------ commits


def commit_subject(
    db: str,
    path: str | Path,
    i: Mapping[str, Any],
    st: object,
    reason: str | None = None,
    *,
    base: str | None = None,
) -> str:
    """First commit on a branch: the ticket title. Later commits: the reason, else
    `Continue work on <id>`; never a review verdict (ADR-0036).
    """
    rng = f"refs/heads/{base or base_of(db)}..HEAD"
    ahead = git("rev-list", "--count", rng, cwd=path, check=False).stdout.strip()
    if ahead in ("", "0"):
        return i.get("title", i["id"])
    if reason:
        return reason
    return f"Continue work on {i['id']}"


def commit_all(path: str | Path, subject: str, body: str, *, allow_empty: bool = False) -> None:
    git("add", "-A", cwd=path)
    staged = git("diff", "--cached", "--quiet", cwd=path, check=False).returncode
    head = git("rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=path, check=False)
    if staged or head.returncode == 0:
        git("commit", "-m", subject[:72], "-m", body, cwd=path)
    elif allow_empty:
        git("commit", "--allow-empty", "-m", subject[:72], "-m", body, cwd=path)


def _tree_file(cwd: str | Path, rev: str, path: str) -> tuple[str, str | None]:
    """One tree entry at `rev`: ("absent", None), ("not-a-file", None) or ("text", text).

    Only a single `100644`/`100755` blob record for exactly `path` is read (ADR-0150)."""
    try:
        r = git("ls-tree", "-z", "--full-tree", rev, "--", path, cwd=cwd, check=False)
    except OSError:
        return "absent", None
    if r.returncode != 0:
        return "absent", None
    records = [x for x in (r.stdout or "").split("\0") if x]
    if len(records) != 1:
        return "absent", None
    meta, sep, name = records[0].partition("\t")
    fields = meta.split(" ")
    if not sep or name != path or len(fields) != 3:
        return "absent", None
    mode, otype, oid = fields
    if otype != "blob" or mode not in ("100644", "100755"):
        return "not-a-file", None
    if not OID_RE.fullmatch(oid):
        return "absent", None
    try:
        c = git("cat-file", "blob", oid, cwd=cwd, check=False)
    except OSError:
        return "absent", None
    if c.returncode != 0:
        return "absent", None
    return "text", c.stdout or ""


def tree_line_counts(
    cwd: str | Path,
    rev: str,
    match: Callable[[str], bool],
    count: Callable[[bytes], int],
) -> dict[str, int]:
    """Path -> `count(content)` for the regular-file blobs of `rev` whose path `match` accepts.

    One `git ls-tree -r -z --full-tree` and one `git cat-file --batch`; symlinks and submodules
    are skipped; the working tree is never read (REQ-731, ADR-0169). A git failure raises
    RuntimeError naming the command."""
    if rev.startswith("-"):
        raise ValueError(f"invalid revision: {rev!r}")
    ls_cmd = ["git", "ls-tree", "-r", "-z", "--full-tree", rev]
    r = git("ls-tree", "-r", "-z", "--full-tree", rev, cwd=cwd, check=False, binary=True)
    if r.returncode != 0:
        err = r.stderr.decode("utf-8", "replace")
        raise RuntimeError(f"{' '.join(ls_cmd)} failed: {one_line(err)}")
    wanted: list[tuple[str, str]] = []
    for raw in r.stdout.split(b"\0"):
        rec = os.fsdecode(raw)  # lossless for non-UTF-8 names (surrogateescape)
        meta, sep, path = rec.partition("\t")
        fields = meta.split(" ")
        if not sep or len(fields) != 3:
            continue
        mode, otype, oid = fields
        if otype != "blob" or mode not in ("100644", "100755"):
            continue
        if not OID_RE.fullmatch(oid) or not match(path):
            continue
        wanted.append((path, oid))
    if not wanted:
        return {}
    blobs = _read_blobs(cwd, [oid for _, oid in wanted])
    return {path: count(blob) for (path, _), blob in zip(wanted, blobs, strict=True)}


def _read_blobs(cwd: str | Path, oids: list[str]) -> list[bytes]:
    """The contents of `oids`, in order, through one `git cat-file --batch`.

    A non-zero exit, a `missing` or malformed header or a short read raises RuntimeError."""
    cat_cmd = ["git", "cat-file", "--batch"]
    stdin = "".join(f"{oid}\n" for oid in oids).encode()
    p = git("cat-file", "--batch", cwd=cwd, check=False, binary=True, input=stdin)
    if p.returncode != 0:
        err = p.stderr.decode("utf-8", "replace")
        raise RuntimeError(f"{' '.join(cat_cmd)} failed: {one_line(err)}")
    out = p.stdout
    pos = 0
    blobs: list[bytes] = []
    for oid in oids:
        nl = out.find(b"\n", pos)
        header = out[pos:nl].decode("utf-8", "replace").split(" ") if nl >= 0 else []
        if len(header) != 3 or header[1] != "blob" or not header[2].isdigit():
            raise RuntimeError(f"{' '.join(cat_cmd)}: object {oid} missing or malformed")
        size = int(header[2])
        start = nl + 1
        if len(out) < start + size + 1:
            raise RuntimeError(f"{' '.join(cat_cmd)}: short read for object {oid}")
        if out[start + size : start + size + 1] != b"\n":
            raise RuntimeError(f"{' '.join(cat_cmd)}: bad terminator after object {oid}")
        blobs.append(out[start : start + size])
        pos = start + size + 1
    return blobs


def tree_file(cwd: str | Path, rev: str, path: str) -> tuple[str, str | None]:
    """Public reader of one tree entry at `rev` (ADR-0150): `_tree_file` for other modules."""
    return _tree_file(cwd, rev, path)


def tree_sources(
    cwd: str | Path,
    rev: str,
    roots: Sequence[str],
    suffix: str = ".py",
    max_bytes: int = 1_000_000,
) -> tuple[dict[str, str], list[str]]:
    """Path -> decoded text of the `suffix` regular-file blobs of `rev` under `roots`, and the
    sorted paths skipped for exceeding `max_bytes` (ADR-0170, REQ-737).

    One `git ls-tree -r -z -l --full-tree` and one `git cat-file --batch`; symlinks and
    submodules are not read, the working tree never; text is UTF-8 with replacement. A git
    failure raises RuntimeError naming the command."""
    if rev.startswith("-") or any(root.startswith("-") for root in roots):
        raise ValueError(f"invalid revision or root: {rev!r} {list(roots)!r}")
    if not roots:
        return {}, []  # no pathspec would list the whole tree
    ls_cmd = ["git", "ls-tree", "-r", "-z", "-l", "--full-tree", rev, "--", *roots]
    r = git("ls-tree", "-r", "-z", "-l", "--full-tree", rev, "--", *roots,
            cwd=cwd, check=False, binary=True)  # fmt: skip
    if r.returncode != 0:
        err = r.stderr.decode("utf-8", "replace")
        raise RuntimeError(f"{' '.join(ls_cmd)} failed: {one_line(err)}")
    wanted: list[tuple[str, str]] = []
    skipped: list[str] = []
    for raw in r.stdout.split(b"\0"):
        meta, sep, path = os.fsdecode(raw).partition("\t")
        fields = meta.split()
        if not sep or len(fields) != 4 or not path.endswith(suffix):
            continue
        mode, otype, oid, size = fields
        if otype != "blob" or mode not in ("100644", "100755") or not OID_RE.fullmatch(oid):
            continue
        if not size.isdigit():
            continue
        if int(size) > max_bytes:
            skipped.append(path)
            continue
        wanted.append((path, oid))
    if not wanted:
        return {}, sorted(skipped)
    blobs = _read_blobs(cwd, [oid for _, oid in wanted])
    texts = {
        p: b.decode("utf-8", errors="replace") for (p, _), b in zip(wanted, blobs, strict=True)
    }
    return texts, sorted(skipped)


def change_proposal_text(db: str, entry: dict) -> str | None:
    """The proposal of the merged change at the merge commit, read from the change folder or,
    when the change was archived, from its `archive/<date>-<name>` folder; None when unreadable
    (the caller must then treat every candidate as partial, see `candidate_coverage`).
    Only a regular tree entry is read; a present non-regular `proposal.md` or `spec.md`
    makes the result None without looking further (ADR-0150)."""
    commit, key = entry.get("commit"), entry.get("change")
    if not (isinstance(commit, str) and OID_RE.fullmatch(commit) and isinstance(key, str)):
        return None
    folder = key.split(":", 1)[-1]
    if folder.startswith(("/", "-")) or ".." in folder.split("/"):
        return None

    def read(where: str) -> tuple[bool, str | None]:
        """(stop, text): stop is True for a present non-regular entry."""
        for name in ("proposal.md", "spec.md"):
            kind, body = _tree_file(repo_path(db), commit, f"{where}/{name}")
            if kind == "not-a-file":
                return True, None
            if kind == "text":
                return False, body or ""
        return False, None

    stop, text = read(folder)
    if stop:
        return None
    if text is not None:
        return text
    try:
        change = dispatch.check_change_name(folder.rsplit("/", 1)[-1])
        r = git(
            "ls-tree", "--name-only", commit, "--", "openspec/changes/archive/",
            cwd=repo_path(db), check=False,
        )  # fmt: skip
    except (ValueError, OSError):
        return None
    if r.returncode != 0:
        return None
    pattern = re.compile(r"\d{4}-\d{2}-\d{2}-" + re.escape(change))
    found = sorted(
        last for line in r.stdout.split("\n") if pattern.fullmatch(last := line.rsplit("/", 1)[-1])
    )
    return read(f"openspec/changes/archive/{found[-1]}")[1] if found else None


def _head(path: str | Path, rev: str = "HEAD") -> str:
    """`git rev-parse <rev>` in path; "" on any failure."""
    return vcs("").resolve(rev, at=Path(path)) or ""


def ref_dir(db: str) -> Path:
    """Directory for ref-only git calls: the git dir, so the main checkout is never a cwd."""
    git_dir = Path(repo_path(db)) / ".git"
    return git_dir if git_dir.is_dir() else Path(repo_path(db))


def _base_merge_on(rp: str | Path, head: str, accepted: set[str], base: str) -> bool:
    """True when `head` is a merge of `base` onto an accepted head (REQ-130 a)."""
    try:
        r = git("rev-list", "--parents", "-n", "1", head, cwd=rp, check=False)
        if r.returncode:
            return False
        ids = r.stdout.split()
        if not all(re.fullmatch(r"[0-9a-f]{40,64}", x) for x in ids):
            return False
        if (
            ids
            and ids[0] == head
            and any(
                git("merge-base", "--is-ancestor", a, head, cwd=rp, check=False).returncode == 0
                for a in accepted
            )
        ):
            # A branch without a commit of its own is fast-forwarded to the base: orch's update.
            r = git("merge-base", "--is-ancestor", head, f"refs/heads/{base}", cwd=rp, check=False)
            if r.returncode == 0:
                return True
        if len(ids) != 3:
            return False
        if ids[0] != head or ids[1] not in accepted:
            return False
        r = git("merge-base", "--is-ancestor", ids[2], f"refs/heads/{base}", cwd=rp, check=False)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _common_git_dir(db: str) -> Path | None:
    r = git("rev-parse", "--git-common-dir", cwd=repo_path(db), check=False)
    out = r.stdout.strip()
    return (repo_path(db) / out).resolve() if r.returncode == 0 and out else None


@contextmanager
def throwaway_clone(db: str, name: str, tip: str) -> Iterator[Path]:
    """A detached throwaway clone of `tip` sharing objects with the repo (ADR-0026 D5).

    The clone has its own copies of the branch refs and no remote, so read-only commands such
    as `git diff $BASE...$BRANCH` work while nothing the summarizer commits, moves or creates
    reaches the repository's branches (REQ-132 a, REQ-151).
    """
    rp = repo_path(db)
    root = C.wt_root / db
    path = root / name
    if path.parent.resolve() != root.resolve():
        raise ValueError(f"Throwaway clone escapes {root}: {path}")

    def remove() -> None:
        if path.is_symlink():
            path.unlink()
        elif path.exists():
            shutil.rmtree(path, ignore_errors=True)

    try:
        if path.exists() or path.is_symlink():
            remove()
        path.parent.mkdir(parents=True, exist_ok=True)
        git("clone", "--quiet", "--shared", "--no-checkout", str(rp), str(path), cwd=rp)
        git("remote", "remove", "origin", cwd=path)
        # Detach first: fetch refuses to update the checked-out branch.
        git("checkout", "--quiet", "--detach", tip, cwd=path)
        git("fetch", "--quiet", "--no-tags", str(rp), "+refs/heads/*:refs/heads/*", cwd=path)
        yield path
    finally:
        remove()


def tag_exists(db: str, tag: str) -> bool:
    return (
        git(
            "rev-parse", "-q", "--verify", f"refs/tags/{tag}", cwd=ref_dir(db), check=False
        ).returncode
        == 0
    )


def create_tag(db: str, tag: str, msg: str, commit: str) -> None:
    """Create the new annotated tag `tag` on `commit`; never forces, never touches another tag."""
    if not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
        raise ValueError(f"bad tag name: {tag!r}")
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
        raise ValueError(f"bad commit id: {commit!r}")
    if tag_exists(db, tag):
        raise RuntimeError(f"tag {tag} exists; the existing tag is unchanged")
    r = git("tag", "-a", tag, "-m", msg, commit, cwd=ref_dir(db), check=False)
    if r.returncode != 0:
        raise RuntimeError(f"git tag {tag} failed: {(r.stderr or '').strip()[-300:]}")


@contextmanager
def release_worktree(
    db: str, version: str, branch: str, commit: str, reuse: tuple[str, ...] = ()
) -> Iterator[Path]:
    """The orch-owned linked worktree of the release commit (ADR-0026 D6, step 2).

    A linked worktree is needed because the release branch must exist in the repo for
    `merge_into`. HEAD is detached at the branch tip, so the branch is moved only by
    `GitVcs.move_branch` (ADR-0019), never by a commit or merge in the worktree.
    An existing `branch` is reused only when its tip is one of `reuse` (orch's own
    release commit, or `commit` itself when an earlier attempt failed before committing). The
    worktree is removed on every outcome; the branch stays (REQ-153 g).
    """
    if not re.fullmatch(r"\d+\.\d+\.\d+", version) or branch.startswith("-"):
        raise ValueError(f"bad release version or branch: {version!r} {branch!r}")
    rp = repo_path(db)
    root = C.wt_root / db
    path = root / ("_release-" + version)
    if path.parent.resolve() != root.resolve():
        raise ValueError(f"Release worktree escapes {root}: {path}")

    def remove() -> None:
        if path.is_symlink():
            path.unlink()  # never followed: git would remove the worktree it points to
        else:
            git("worktree", "remove", "--force", str(path), cwd=rp, check=False)
            if path.exists():
                shutil.rmtree(path, ignore_errors=True)
        git("worktree", "prune", cwd=rp, check=False)

    try:
        if path.exists() or path.is_symlink():
            remove()
        path.parent.mkdir(parents=True, exist_ok=True)
        r = git(
            "rev-parse", "-q", "--verify", f"refs/heads/{branch}^{{commit}}", cwd=rp, check=False
        )
        if r.returncode == 0:
            if r.stdout.strip() not in reuse:
                raise RuntimeError(
                    f"branch {branch} exists and is not orch's release commit; "
                    "delete it or skip release"
                )
            if others := vcs(db).checkouts(branch):
                raise RuntimeError(
                    f"git worktree add failed: {branch} is checked out in {others[0]}"
                )
            r = git("worktree", "add", "--detach", str(path), branch, cwd=rp, check=False)
        else:
            r = git("branch", branch, commit, cwd=rp, check=False)
            if r.returncode == 0:
                r = git("worktree", "add", "--detach", str(path), branch, cwd=rp, check=False)
        if r.returncode:
            raise RuntimeError(f"git worktree add failed: {(r.stderr or '').strip()[-300:]}")
        yield path
    finally:
        remove()


def _change_worktree(db: str, name: str) -> Path:
    """Temporary integration worktree, confined to this repo's worktree directory."""
    root = C.wt_root / db
    path = root / ("_change-" + name.replace("/", "-"))
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Integration worktree escapes {root}: {path}")
    return path


def _base_moved_since(db: str, ticket: dict, base: str) -> bool:
    """Whether the base head differs from the head the resolution ticket recorded at creation.

    `_create_resolution` writes both heads into the description. A missing or unreadable head
    counts as unmoved: the episode then goes to the human instead of getting a second ticket.
    """
    m = re.search(
        rf"^Merging {re.escape(one_line(base, 200))} \(([0-9a-f]{{40,64}})\) into ",
        str(ticket.get("description") or ""),
        re.MULTILINE,
    )
    if m is None:
        return False
    current = git("rev-parse", f"refs/heads/{base}", cwd=repo_path(db), check=False).stdout.strip()
    return bool(current) and current != m.group(1)


@dataclass(frozen=True)
class PushResult:
    ok: bool
    reason: str | None


_DEFAULT_PREFIXES = ("feature", "fix", "docs", "chore")


_NO_PROMPT = {"GIT_TERMINAL_PROMPT": "0"}


def _review_branch_allowed(db: str, branch: str, tip: str) -> bool:
    if not BRANCH_RE.fullmatch(branch) or branch.startswith("-") or not OID_RE.fullmatch(tip):
        return False
    refused = {base_of(d) for d in C.repos} | {base_of(db)}
    for table in (C.pipelines.get(db), getattr(C, "releases", {}).get(db)):
        if table and table.get("release_branch"):
            refused.add(table["release_branch"])
    if branch in refused:
        return False
    configured = C.general.get("branch_prefixes", {})
    prefixes = set(_DEFAULT_PREFIXES) | {p for p in configured.values() if isinstance(p, str) and p}
    return any(branch.startswith(f"{p}/") and len(branch) > len(p) + 1 for p in prefixes)


def push_review_branch(db: str, unit_branch: str, tip: str) -> PushResult:
    """Push a waiting unit's own branch fast-forward; the only `git push` of orch (ADR-0090)."""
    from .. import reviewreq as adapters_reviewreq

    if not _review_branch_allowed(db, unit_branch, tip):
        log(f"review request: refused branch {unit_branch!r}")
        return PushResult(False, "branch refused")
    remote = (adapters_reviewreq.settings(db) or {}).get("remote", "origin")
    base, cwd = base_of(db), ref_dir(db)
    ls = sh(
        ["git", "ls-remote", "--heads", remote, f"refs/heads/{base}"],
        cwd=cwd,
        check=False,
        timeout=60,
        extra_env=_NO_PROMPT,
    )
    published = ls.stdout.split()[0] if ls.returncode == 0 and ls.stdout.split() else ""
    local = git("rev-parse", "-q", "--verify", f"{published}^{{commit}}", cwd=cwd, check=False)
    if not OID_RE.fullmatch(published) or local.returncode:
        log(f"review request: remote base unknown for {base}")
        return PushResult(False, "remote base unknown")
    mb = git("merge-base", f"refs/heads/{base}", tip, cwd=cwd, check=False)
    mb_oid = mb.stdout.strip()
    ok = (
        mb.returncode == 0
        and bool(OID_RE.fullmatch(mb_oid))
        and git("merge-base", "--is-ancestor", mb_oid, published, cwd=cwd, check=False).returncode
        == 0
    )
    if not ok:
        log("review request: base not published")
        return PushResult(False, "base not published")
    r = sh(
        [
            "git",
            "push",
            "--porcelain",
            "--no-follow-tags",
            "--no-verify",
            remote,
            f"{tip}:refs/heads/{unit_branch}",
        ],
        cwd=cwd,
        check=False,
        timeout=120,
        extra_env=_NO_PROMPT,
    )
    flag = ""
    for line in r.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and parts[1].endswith(f":refs/heads/{unit_branch}") and parts[0]:
            flag = parts[0]
    if r.returncode == 0 and flag in ("=", " ", "*"):
        return PushResult(True, None)
    if flag == "!":
        log(f"review branch diverged: {unit_branch}")
        return PushResult(False, "review branch diverged")
    return PushResult(False, "push failed")
