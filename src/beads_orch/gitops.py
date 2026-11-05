"""Git: one worktree per ticket, the read-only snapshot, commits, gate and merge."""

from __future__ import annotations

import bisect
import fnmatch
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, NamedTuple, TypeGuard

from . import approval, confkeys, decisions, flow, hooks, journal, pool
from .beads import (
    all_issues,
    bd_close,
    bd_create,
    change_members,
    change_value_ok,
    dep_add,
    depends_transitively,
    ensure_ticket,
    flaky_note,
    has_label,
    issue,
    label_add,
    label_rm,
    label_value,
    labels,
    notes_append,
    open_descendants,
    open_issues,
    ready,
    related,
    role_of,
    set_priority,
    set_role,
    set_status,
)
from .config import (
    BRANCH_RE,
    GATE_STAGES,
    C,
    Config,
    _bad_chars,
    all_dbs,
    base_of,
    integration_branches,
    integration_conflict_role,
    is_system_level,
    key,
    repo_path,
    root_of,
)
from .core.units import TicketRecord
from .failures import classify_gate
from .gatebackends import (
    _ID_OK,
    RemoteBackend,
    Request,
    ShellBackend,
    StageResult,
    finding,
    run_local,
    run_stage,
    stage_fingerprints,
)
from .hooks import Feature, emit, register_feature
from .notify import event as notify_event
from .notify import safe, ticket_text
from .slots import change_merge_priority
from .slots import count as slot_count
from .slots import limit as slot_limit
from .state import (
    OID_RE,
    IdNumber,
    flagged,
    load_state,
    q_all,
    save_state,
    write_release_trigger,
)
from .store.tickets import _thaw
from .store.tickets import tickets as ticket_repo
from .util import (
    bug_batch_of,
    git,
    log,
    make_run_temp,
    remove_run_temp,
    replan_of,
    run_temp,
    sh,
    utc_z,
)

RESULT_NAME = ".orch-result.json"  # always in the agent's working directory


def ensure_excludes():
    """Keep the agents' result file out of every repo (info/exclude covers all worktrees)."""
    for db in C.repos:
        common = git("rev-parse", "--git-common-dir", cwd=repo_path(db)).stdout.strip()
        exc = (repo_path(db) / common).resolve() / "info" / "exclude"
        exc.parent.mkdir(parents=True, exist_ok=True)
        text = exc.read_text(encoding="utf-8") if exc.exists() else ""
        if RESULT_NAME not in text.split():
            sep = "\n" if text and not text.endswith("\n") else ""
            exc.write_text(text + sep + RESULT_NAME + "\n", encoding="utf-8")


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].rstrip("-")


def branch_prefix(i: dict) -> str:
    return label_value(i, "branch:") or C.general.get("branch_prefixes", {}).get(
        i.get("issue_type") or i.get("type") or "task", "feature"
    )


def branch_name(i):
    return f"{branch_prefix(i)}/{i['id']}-{slug(i.get('title', ''))}"


def wt_path(db, tid):
    return C.wt_root / db / tid


def worktree(db: str, i: dict, st: dict, base: str | None = None) -> tuple[Path, str]:
    tid, rp = i["id"], repo_path(db)
    st["branch"] = st.get("branch") or branch_name(i)
    path, branch = wt_path(db, tid), st["branch"]
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        git("worktree", "prune", cwd=rp, check=False)  # folder deleted by hand
        if git("rev-parse", "--verify", "--quiet", branch, cwd=rp, check=False).returncode == 0:
            git("worktree", "add", str(path), branch, cwd=rp)
        else:
            git(
                "worktree",
                "add",
                "-b",
                branch,
                str(path),
                f"refs/heads/{base or base_of(db)}",
                cwd=rp,
            )
    return path, branch


def is_clean(path):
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


def paths_text(paths: list[str]) -> str:
    """Render conflict paths for a message: at most 20, then `(+N more)`.

    Paths are untrusted (raw names from a tree an agent wrote): each goes through `one_line`."""
    if not paths:
        return "(no paths reported)"
    text = ", ".join(flow.one_line(p, 200) for p in paths[:20])
    if len(paths) > 20:
        text += f" (+{len(paths) - 20} more)"
    return text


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


def remove_worktree(db, tid, branch):
    rp = repo_path(db)
    git("worktree", "remove", "--force", str(wt_path(db, tid)), cwd=rp, check=False)
    if branch:
        git("branch", "-D", branch, cwd=rp, check=False)


REPLANNED_REFS = "refs/orch/replanned"


class KeepError(RuntimeError):
    """The tip of a replanned ticket's branch could not be kept; its branch must stay."""


def _err(r) -> str:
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
    r = git("update-ref", ref, sha, "0" * len(sha), cwd=rd, check=False)  # never overwrites
    if r.returncode:
        raise KeepError(f"git update-ref {ref} failed: {(r.stderr or '').strip()}")
    return ref


def prune_replanned(db: str, tid: str) -> None:
    """Delete the kept tips of a ticket whose tree is merged."""
    try:
        refs = replanned_refs(db, tid)
    except KeepError:
        return  # unreadable refs stay
    for name, _ in refs:
        git("update-ref", "-d", name, cwd=ref_dir(db), check=False)


def prune_closed_replanned(db: str) -> list[str]:
    """Delete the kept tips of every replanned ticket whose tree (itself and its sub-tickets)
    is closed, merged or not; returns the deleted refs. A tree with open work, a ticket that is
    not found and a repo whose tickets cannot be read keep their refs. Only refs/orch/replanned."""
    rd = ref_dir(db)
    r = git("for-each-ref", "--format=%(refname)", f"{REPLANNED_REFS}/", cwd=rd, check=False)
    roots = set()
    for line in r.stdout.splitlines():
        parts = line.strip().split("/")
        if len(parts) == 5:  # refs/orch/replanned/<tid>/<n>
            roots.add(parts[3])
    if not roots:
        return []
    try:
        rows = all_issues(db)
    except Exception:  # noqa: BLE001 - unreadable status keeps the refs
        return []
    gone: list[str] = []
    for root in sorted(roots):
        tree = [x for x in rows if x.get("id") == root or str(x.get("id")).startswith(root + ".")]
        if any(x.get("id") == root for x in tree) and all(
            x.get("status") == "closed" for x in tree
        ):
            try:
                gone += [name for name, _ in replanned_refs(db, root)]
            except KeepError:
                continue
            prune_replanned(db, root)
    return gone


def refresh_snapshot(dbs, root=None):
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


@contextmanager
def snapshot_lease(dbs) -> Iterator[Path]:
    """Lease a snapshot slot, reset `dbs` in it and yield its root for the run's duration."""
    with pool.lease_snapshot_slot(_max_slots()) as k:
        root = pool.slot_root(C.snap, k)
        refresh_snapshot(dbs, root)
        yield root


def _max_slots() -> int:
    from . import schedule  # lazy: agentcli must not import it (REQ-255)

    return schedule.current().max_parallel


def reference_dbs(rc, db):
    """The repos whose snapshots a run of role config `rc` in `db` reads."""
    ref = rc.get("reference", "system")
    if ref == "all":
        return all_dbs()
    if ref == "system" and is_system_level(C.system) and db != C.system:
        return [C.system]
    return []


@contextmanager
def reference_lease(rc, db) -> Iterator[tuple[Path, list[Path]]]:
    """The snapshot root and reference dirs of a run; no slot is leased without references."""
    dbs = reference_dbs(rc, db)
    if not dbs:
        yield C.snap, []
        return
    with snapshot_lease(dbs) as root:
        yield root, [root / d for d in dbs]


def reference_dirs(rc, db, root=None):
    dbs = reference_dbs(rc, db)
    return refresh_snapshot(dbs, root) if dbs else []


# ------------------------------------------------------------------ commits


def commit_subject(db, path, i, st, reason=None, *, base: str | None = None):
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


def commit_body(tid, res, tool, decision=None):
    parts = [res.get("summary") or ""]
    if res.get("origin"):
        parts.append(f"Origin: {res['origin']}")
    if decision:
        parts.append(f"Decision: {decision['text']}")
    parts.append(f"Ticket: {tid}")
    trailer = C.tools.get(tool, {}).get("coauthor")
    if trailer:
        parts.append(f"Co-Authored-By: {trailer}")
    return "\n\n".join(p for p in parts if p)


def commit_all(path, subject, body, *, allow_empty=False):
    git("add", "-A", cwd=path)
    staged = git("diff", "--cached", "--quiet", cwd=path, check=False).returncode
    head = git("rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=path, check=False)
    if staged or head.returncode == 0:
        git("commit", "-m", subject[:72], "-m", body, cwd=path)
    elif allow_empty:
        git("commit", "--allow-empty", "-m", subject[:72], "-m", body, cwd=path)


# ------------------------------------------------------------------ gate and merge


SCOPES = journal.SCOPES


class FixCandidate(NamedTuple):
    """An open ticket's own test command and description, used only for comparison."""

    id: str
    test: str
    description: str


def _test_line_entry(i: dict) -> str | None:
    """Find the first TEST: line, distinguishing an empty value from no line."""
    for line in (i.get("description") or "").splitlines():
        if line.strip().upper().startswith("TEST:"):
            return line
    return None


_NON_STRING_TEST_LOGGED: set[str] = set()


def gate_command(i: dict) -> tuple[str, str] | None:
    """The ticket's gate command and its source: `metadata.test` first, else the TEST: line.

    Returns (command, "field" | "description"), or None when neither exists (ADR-0082). A
    `test` value that is not a string is ignored and logged once per ticket and process.
    """
    metadata = i.get("metadata")
    value = metadata.get("test") if isinstance(metadata, dict) else None
    if isinstance(value, str):
        return value.strip().strip("`"), "field"
    if isinstance(metadata, dict) and "test" in metadata:
        tid = str(i.get("id"))
        if tid not in _NON_STRING_TEST_LOGGED:
            _NON_STRING_TEST_LOGGED.add(tid)
            log(f"{tid}: metadata test is not a string, ignored")
    line = _test_line_entry(i)
    if line is None:
        return None
    return line.split(":", 1)[1].strip().strip("`"), "description"


def test_line(i: dict) -> str:
    """The ticket's gate command, without consulting configured commands."""
    found = gate_command(i)
    return found[0] if found is not None else ""


def gate_row(db: str, i: dict) -> dict:
    """`i` when it carries `metadata`, else its `bd show` row; `i` again if the fetch fails."""
    if "metadata" in i:
        return i
    try:
        row = issue(db, i["id"])
    except Exception:  # noqa: BLE001 - a failing bd call never stops the loop
        return i
    return row if isinstance(row, dict) and row and row.get("id") == i["id"] else i


def path_tokens(text: str) -> list[str]:
    """At most 100 distinct path tokens, for whole-token comparison only."""
    tokens: dict[str, None] = {}
    for token in re.split(r"[\s,;()`'\"]+", text):
        token = token.split("::", 1)[0].rstrip(".:").removeprefix("./")
        if token:
            tokens[token] = None
            if len(tokens) == 100:
                break
    return list(tokens)


def files_paths(description: str) -> list[str]:
    """Tokens from the first Files: line and its immediately following list."""
    lines = iter(description.splitlines())
    for line in lines:
        if line.strip().upper().startswith("FILES:"):
            text = [line.split(":", 1)[1]]
            for following in lines:
                if not following.strip().startswith(("- ", "* ")):
                    break
                text.append(following)
            return path_tokens("\n".join(text))
    return []


def id_order(tid: str) -> tuple:
    """Order dotted or hyphenated ticket ids with numeric parts sorted numerically."""
    return tuple((0, int(p)) if p.isdigit() else (1, p) for p in re.split(r"[.-]", tid))


def shared_failure_fix(
    failing: Sequence[str],
    changed: Collection[str],
    candidates: Sequence[FixCandidate],
    ready_order: Sequence[str],
) -> str | None:
    """Choose a ticket naming all failing files; ticket text is never used for I/O."""
    files = list(dict.fromkeys(tid.split("::", 1)[0] for tid in failing))
    if not files or any(file in changed for file in files):
        return None
    matches = [
        c.id
        for c in candidates
        if set(files) <= set(path_tokens(c.test)) | set(files_paths(c.description))
    ]
    return min(
        matches,
        key=lambda tid: (0, ready_order.index(tid)) if tid in ready_order else (1, id_order(tid)),
        default=None,
    )


def attempt_check(db: str) -> str:
    """`attempt_check_command` of repo `db` when a non-empty string, else "" (ADR-0040)."""
    check = C.repos[db].get("attempt_check_command")
    return check if isinstance(check, str) and check else ""


def test_cmd(i, db, merge=False, *, scope: str = "full"):
    """The gate command text; an attempt gate with a check is `<check> && <command>`."""
    selected = _selected_cmd(i, db, merge, scope=scope)
    check = "" if merge or not selected else attempt_check(db)
    return f"{check} && {selected}" if check else selected


def _selected_cmd(i, db, merge=False, *, scope: str = "full") -> str:
    """Merge: the scope's command, else test_command, else the TEST: line.

    The scope's command is `integration_test_command` for scope "integration" when it is a
    non-empty string. Attempt: TEST: line, attempt_test_command, test_command; `scope` is
    ignored when merge is False.
    """
    if merge:
        scoped = C.repos[db].get("integration_test_command") if scope == "integration" else None
        if isinstance(scoped, str) and scoped:
            return scoped
        if C.repos[db].get("test_command"):
            return C.repos[db]["test_command"]
    found = gate_command(i)
    if found is not None:
        return found[0]
    attempt = C.repos[db].get("attempt_test_command")
    if not merge and isinstance(attempt, str) and attempt:
        return attempt
    return C.repos[db].get("test_command", "")


def glob_match(pattern: str, path: str) -> bool:
    """Match segment globs iteratively in O(pattern segments * path segments)."""
    patterns = pattern.split("/")
    segments = path.split("/")
    reachable = {0}
    for part in patterns:
        if not reachable:
            return False
        if part == "**":
            # Zero or more segments from any reachable index covers this entire suffix.
            reachable = set(range(min(reachable), len(segments) + 1))
        else:
            reachable = {
                index + 1
                for index in reachable
                if index < len(segments) and fnmatch.fnmatchcase(segments[index], part)
            }
    return len(segments) in reachable


class RuleChoice(NamedTuple):
    names: tuple[str, ...]
    command: str
    reason: str


def compose(commands: Sequence[str]) -> str:
    """Keep one command verbatim, or guard each of several commands in order."""
    if len(commands) == 1:
        return commands[0]
    return " && ".join("{ " + command + "\n}" for command in commands)


def choose_rules(rules: Sequence[Mapping], stage: str, paths: tuple[str, ...] | None) -> RuleChoice:
    """Choose validated rules only when they cover every changed path."""
    eligible = [rule for rule in rules if stage in rule.get("stages", GATE_STAGES)]
    if not eligible:
        return RuleChoice((), "", "")
    if paths is None:
        return RuleChoice((), "", "changed paths unknown")
    if not paths:
        return RuleChoice((), "", "no changed paths")

    matched = [False] * len(eligible)
    for path in paths:
        covered = False
        for index, rule in enumerate(eligible):
            if any(glob_match(pattern, path) for pattern in rule["paths"]):
                matched[index] = True
                covered = True
        if not covered:
            return RuleChoice((), "", f"{flow.one_line(path, 200)} matches no rule")

    chosen = [rule for rule, used in zip(eligible, matched, strict=True) if used]
    names = tuple(rule["name"] for rule in chosen)
    commands = list(dict.fromkeys(rule["command"] for rule in chosen))
    return RuleChoice(names, compose(commands), "")


def gate_script(setup: str, command: str, check: str = "") -> str:
    """The script for the gate shell (ADR-0011 Decision 1, ADR-0040 Decision 2).

    `command` alone when setup and check are empty; the setup and check blocks each report
    their failure through ORCH_GATE_STATUS.
    """
    head = ""
    for name, body in (("setup", setup), ("check", check)):
        if not body:
            continue
        mark = '[ -z "${ORCH_GATE_PHASES:-}" ] || printf '
        begin = f"{mark}'begin {name}\\n' >> \"$ORCH_GATE_PHASES\"\n"
        end = f'{mark}\'end {name} %s\\n\' "$s" >> "$ORCH_GATE_PHASES"'
        ok = f"}} && s=0 || s=$?\n{end}\n"
        fail = f'[ "$s" = 0 ] || {{ printf {name} > "$ORCH_GATE_STATUS"; exit "$s"; }}\n'
        head += f"{begin}{{ {body}\n{ok}{fail}"
    return head + command


def _remove_status(status: str) -> None:
    """Remove the gate status file; a failed removal is logged, never raised."""
    try:
        Path(status).unlink(missing_ok=True)
    except OSError as e:
        log(f"gate status file not removed: {e}")


def _status_word(status: str) -> str:
    """The stripped content of the status file; any problem means ""."""
    try:
        fd = os.open(status, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return ""
            return os.read(fd, 64).decode("utf-8", errors="replace").strip()
        finally:
            os.close(fd)
    except OSError:
        return ""


def _setup_failed(status: str) -> bool:
    """True when the status file holds exactly `setup`; any problem means False."""
    return _status_word(status) == "setup"


def _as_text(value: object) -> str:
    """Output attached to a TimeoutExpired: str, bytes or None."""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value if isinstance(value, str) else ""


class GateFiles(NamedTuple):
    """The data files of one gate (ADR-0028 Decisions 2 and 4)."""

    env: dict[str, str]  # ORCH_GATE_SCOPE, and ORCH_GATE_CHANGED / ORCH_GATE_REPORT when made
    changed: str  # path of the changed-paths file, "" when none
    report: str  # path of the report directory, "" when none
    run_dir: str = ""  # the per-run directory holding both (ADR-0042), "" when none


def run_root() -> Path:
    """Where per-run temp dirs go: `[workspace] temp_root`, or the system temp dir unloaded."""
    root = getattr(C, "tmp_root", None)
    return root if isinstance(root, Path) else Path(tempfile.gettempdir())


def changed_paths(path: str, changed_base: str | None) -> tuple[str, ...] | None:
    """The paths changed against `changed_base` by git's own diff; None when git cannot tell."""
    if changed_base is None:
        return None
    try:
        r = sh(
            ["git", "diff", "--name-only", "-z", "--no-renames", "--no-ext-diff"]
            + [f"{changed_base}...HEAD", "--"],
            cwd=path,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode:
        return None
    return tuple(p for p in r.stdout.split("\0") if p)


def _changed_paths(path: str, changed_base: str | None) -> bytes:
    """NUL-separated changed paths against `changed_base`; `*\0` when git cannot tell."""
    return _changed_bytes(changed_paths(path, changed_base))


def _changed_bytes(paths: tuple[str, ...] | None) -> bytes:
    if paths is None:
        return b"*\0"
    return "".join(p + "\0" for p in paths).encode("utf-8", errors="replace")


_NOT_COMPUTED: tuple[str, ...] = ("<not computed>",)  # sentinel, compared by identity


def gate_files(
    path: str,
    scope: str,
    *,
    changed: bool,
    changed_base: str | None,
    report: bool,
    paths: tuple[str, ...] | None = _NOT_COMPUTED,
) -> GateFiles:
    """Create the gate's data files (ADR-0028 Decisions 2 and 4); a git failure writes `*`.

    Both go into one per-run directory under `run_root()` (ADR-0042), removed with them.
    `paths` is the diff run_gate already computed; left out, it is computed here.
    """
    env = {"ORCH_GATE_SCOPE": scope}
    changed_path = report_path = ""
    data = b""
    if changed:
        if changed_base == "":
            data = b""
        elif paths is _NOT_COMPUTED:
            data = _changed_paths(path, changed_base)
        else:
            data = _changed_bytes(paths)
    run_dir = make_run_temp(run_root(), "files") if changed or report else None
    where = None if run_dir is None else str(run_dir)
    try:
        if changed:
            fd, changed_path = tempfile.mkstemp(prefix="orch-gate-changed-", dir=where)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            env["ORCH_GATE_CHANGED"] = changed_path
        if report:
            report_path = tempfile.mkdtemp(prefix="orch-gate-report-", dir=where)
            env["ORCH_GATE_REPORT"] = report_path
    except OSError:
        remove_gate_files(GateFiles(env, changed_path, report_path, where or ""))
        raise
    return GateFiles(env, changed_path, report_path, where or "")


def remove_gate_files(f: GateFiles) -> None:
    """Remove both and their per-run directory; a failed removal is logged, never raised."""
    try:
        _remove_gate_files(f)
    finally:
        if f.run_dir:
            remove_run_temp(Path(f.run_dir))


def _remove_gate_files(f: GateFiles) -> None:
    if f.changed:
        try:
            Path(f.changed).unlink(missing_ok=True)
        except OSError as e:
            log(f"gate changed-paths file not removed: {e}")
    if f.report:
        try:
            shutil.rmtree(f.report)
        except OSError as e:
            log(f"gate report directory not removed: {e}")


_gate_readings = threading.local()  # (peak_rss_mb, cpu_s, phases) of this thread's last _gate_once


_gate_profile = threading.local()  # (gate_workers, nice, cpus) of this thread's last _gate_once


_gate_started = threading.local()  # (start, monotonic) after admission of this thread's last gate


_gate_hang = threading.local()  # (idle_max_s, (idle_s, after_s) | None) of the last local gate


def _take_hang() -> tuple[int | None, tuple[int, int] | None]:
    """The hang readings of the last local gate of this thread, cleared by the read."""
    got = getattr(_gate_hang, "value", None) or (None, None)
    _gate_hang.value = None
    return got


def _take_started(default: tuple[datetime, float]) -> tuple[datetime, float]:
    """When the last `_gate_once` of this thread's process started (after admission), once."""
    got = getattr(_gate_started, "value", None) or default
    _gate_started.value = None
    return got


def _take_readings() -> tuple[float | None, float | None, list[dict] | None]:
    """The readings of the last `_gate_once` of this thread, cleared by the read."""
    got = getattr(_gate_readings, "value", None) or (None, None, None)
    _gate_readings.value = None
    return got


def _take_profile() -> tuple[int | None, int, int | None]:
    """The (gate_workers, nice, cpus) of the last `_gate_once` of this thread, cleared by the
    read."""
    got = getattr(_gate_profile, "value", None) or (None, 0, None)
    _gate_profile.value = None
    return got


_estimates: pool.Estimates | None = None


def pool_need(work: str, db: str, tool: str, *, gate: bool) -> pool.Need:
    """The admission need of one start, with memory and cores from the journal's history."""
    global _estimates
    if pool._admission is None:  # outside `orch run` nothing waits, so nothing is estimated
        return pool.Need(work=work, repo=db, tool=tool, gate=gate, mem_mb=None, cores=None)
    if _estimates is None or _estimates.path != journal.path():
        _estimates = pool.Estimates()
    profile = None
    if gate:
        from . import schedule  # lazy: agentcli must not import it (REQ-255)

        act = schedule.current()
        profile = (
            _safe(lambda: schedule.host_info().host),
            act.gate_workers or _safe(schedule.usable_cpus),
            act.nice or 0,
        )
    mem, cores, source = _estimates.estimate(work, db, tool, profile)
    return pool.Need(
        work=work, repo=db, tool=tool, gate=gate, mem_mb=mem, cores=cores, source=source
    )


def _gate_once(
    db: str,
    path: str,
    setup: str,
    command: str,
    timeout: int,
    *,
    env: Mapping[str, str] | None = None,
    check: str = "",
    profile: bool = True,
    stage: str = "",
    ticket: str = "",
) -> tuple[int | None, str, bool, bool]:
    """(returncode or None on timeout, stdout+stderr, setup_failed, check_failed).

    With a `stage` (attempt, rerun, merge, release, pipeline) the process start waits for
    `pool.admit` as a gate (ADR-0046 D3); without one, as for `probe_gate`, it starts at once.

    `profile`: the active schedule profile adds ORCH_GATE_WORKERS to the environment and lowers
    the priority of the process group (ADR-0045 D6, D7); only the environment, so the
    fingerprint and the recorded command stay as they are.

    The run gets its own temp dir under `run_root()` as TMPDIR, TEMP and TMP, only through the
    environment, so neither the command text nor the reuse fingerprint changes (ADR-0042). It
    holds the status file and is removed afterwards, also after a timeout or an interrupt.
    """
    request = Request(
        repo=db,
        worktree=path,
        tree="",
        commit="",
        stage=stage,
        selector=command,
        check=check,
        setup=setup,
        changed=None,
        report_dir="",
        env=dict(env or {}),
        timeout_s=timeout,
        resources={},
        run_dir="",
        options={},
    )
    run = run_local(ShellBackend({}), request, db=db, stage=stage, ticket=ticket, profile=profile)
    return run.rc, run.output, run.setup_failed, run.check_failed


@dataclass(frozen=True)
class CommandRun:
    rc: int | None
    output: str
    setup_failed: bool
    duration_s: float


def run_command(db: str, path: Path, command: str, timeout: int, ticket: str = "") -> CommandRun:
    """Run an operator command with the repository's gate setup and shell (ADR-0026 D5)."""
    started = time.monotonic()
    _gate_started.value = None
    rc, output, setup_failed, _check_failed = _gate_once(
        db,
        str(path),
        C.repos[db].get("gate_setup", ""),
        command,
        timeout,
        stage="pipeline",
        ticket=ticket,
    )
    _t0, started = _take_started((journal.now(), started))
    return CommandRun(rc, output, setup_failed, time.monotonic() - started)


def probe_gate(db: str, cwd: str, command: str, timeout: int) -> tuple[int | None, bool]:
    """Run `command` like a gate of repo `db` in `cwd` (ADR-0023 D5); output dropped."""
    setup = C.repos[db].get("gate_setup", "")
    rc, _out, setup_failed, _check_failed = _gate_once(
        db, cwd, setup, command, timeout, profile=False
    )
    return rc, setup_failed


_ID_LINE = re.compile(r"^(FAILED|ERROR) (\S+)", re.MULTILINE)


CANDIDATES_LINE_RE = re.compile(r"^Candidates:[ \t]*(?P<ids>[^\n]+)$", re.MULTILINE)
CANDIDATES_MAX = 50


def parse_candidates_line(text: str) -> tuple[list[str], list[str]]:
    """Return `(ids, dropped)` from the first `Candidates:` line of a hand-written proposal.

    Only that line is read, never free text. An id is kept when it fullmatches `_ID_OK`, does
    not start with `-`, is not a duplicate and fits into `CANDIDATES_MAX`.
    """
    m = CANDIDATES_LINE_RE.search(text)
    if m is None:
        return [], []
    ids: list[str] = []
    dropped: list[str] = []
    for part in re.split(r"[,\s]+", m.group("ids")):
        if not part or part in ids:
            continue
        if _ID_OK.fullmatch(part) and not part.startswith("-") and len(ids) < CANDIDATES_MAX:
            ids.append(part)
        else:
            dropped.append(part[:80])
    return ids, dropped


def _hand_written(db: str, e: dict, rec: dict) -> list[str]:
    """Ids of the `Candidates:` line of the proposal at the record's base commit."""
    commit, key = rec.get("commit"), e["change"]
    if not (isinstance(commit, str) and OID_RE.fullmatch(commit) and isinstance(key, str)):
        return []
    folder = key.split(":", 1)[-1]
    if folder.startswith(("/", "-")) or ".." in folder.split("/"):
        return []
    names = ("spec.md",) if rec.get("format") == "speckit" else ("proposal.md",)
    for name in names:
        try:
            r = git("show", f"{commit}:{folder}/{name}", cwd=repo_path(db), check=False)
        except OSError:
            continue
        if r.returncode == 0:
            ids, dropped = parse_candidates_line(r.stdout or "")
            if dropped:
                shown = flow.one_line(approval.clean(", ".join(dropped)), 200)
                log(f"pipeline {db}: close-candidates: dropped from the Candidates line: {shown}")
            return ids
    return []


COVERAGE_LINE_RE = re.compile(
    r"^(?P<pre>[ \t>*+-]*)Coverage:[ \t]*(?P<id>\S+)[ \t]+(?P<kind>[A-Za-z]+)"
    r"[ \t]*[:\-–]?[ \t]*(?P<rest>[^\n]*)$",
    re.MULTILINE | re.IGNORECASE,
)
_DEFERRAL_RE = re.compile(
    r"non-?goals?|out of scope|defer(?:red|ral|rals|s)?|later|remaining|not covered|follow-?up",
    re.IGNORECASE,
)


def _names_id(line: str, tid: str) -> bool:
    """Whether `line` names the id `tid` as a whole id, not as the prefix of a longer one."""
    pat = rf"(?<![\w/:\[\]-])(?<!\w\.){re.escape(tid)}(?![\w/\[\]-]|[.:]\w)"
    return re.search(pat, line) is not None


_FENCE_RE = re.compile(r"^(?:[ \t>*+-]|\d{1,9}[.)](?=[ \t]))*(?P<fence>`{3,}|~{3,})")


def _outside_fences(text: str) -> str:
    """`text` with every line of a fenced code block emptied, so an example in a fence is never
    a declaration. Line count and positions are kept. An unclosed fence hides the rest of the
    text, which fails closed (the declarations are then missing)."""
    out: list[str] = []
    opened: str | None = None
    for line in text.split("\n"):
        m = _FENCE_RE.match(line)
        if opened is None:
            if m:
                opened = m.group("fence")
                out.append("")
            else:
                out.append(line)
            continue
        out.append("")
        # a closing fence: the same character, at least as long, nothing else on the line
        if (
            m
            and m.group("fence")[0] == opened[0]
            and len(m.group("fence")) >= len(opened)
            and not line[m.end() :].strip()
        ):
            opened = None
    return "\n".join(out)


def _coverage_lines(text: str) -> dict[str, list[tuple[str, str, bool]]]:
    """Every `Coverage:` line per id, in order: `(kind, rest, column0)`, `kind` lower-cased.
    Indented, list-item or quoted lines count too (so they cannot hide a conflict). Lines in
    fenced code blocks are not declarations."""
    lines: dict[str, list[tuple[str, str, bool]]] = {}
    for m in COVERAGE_LINE_RE.finditer(_outside_fences(text)):
        lines.setdefault(m.group("id"), []).append(
            (m.group("kind").lower(), m.group("rest").strip(), not m.group("pre"))
        )
    return lines


def _declared_coverage(text: str) -> dict[str, tuple[str, str]]:
    """One `(kind, rest)` per id. Conflicting lines resolve conservatively: when any line of
    an id is not `full` the result is not `full` (its first non-full line, with the first
    non-empty remainder), never the first line alone."""
    declared: dict[str, tuple[str, str]] = {}
    for tid, entries in _coverage_lines(text).items():
        rest = next((r for _, r, _ in entries if r), "")
        # a `full` line with any remainder is ambiguous: it counts as partial
        non_full = [k if k != "full" else "partial" for k, r, _ in entries if k != "full" or r]
        declared[tid] = (non_full[0], rest) if non_full else ("full", "")
    return declared


def candidate_coverage(text: str | None, ids: list[str]) -> dict[str, tuple[str, str]]:
    """Per candidate id: `("full", "")` or `("partial", remaining)`, read from `text`.

    `text` None (the proposal was unreadable, see `change_proposal_text`) counts every id as
    partial: an unreadable declaration never closes a candidate.

    `Coverage: <id> full` or `Coverage: <id> partial: <what remains>` lines declare it (any
    other kind counts as partial, so the candidate stays open). An id without a line counts
    as full only when no line of the proposal that names the id also names a non-goal or
    deferral; otherwise it is partial with an empty remainder (the caller says so in its
    note). Only these lines are read, never other free text as instructions.
    """
    if text is None:
        return {tid: ("partial", "") for tid in ids}
    declared = _declared_coverage(text)
    out: dict[str, tuple[str, str]] = {}
    for tid in ids:
        if tid in declared:
            kind, rest = declared[tid]
            out[tid] = ("full", "") if kind == "full" else ("partial", rest)
            continue
        deferred = any(
            _names_id(line, tid)
            and _DEFERRAL_RE.search(line)
            and not line.startswith(("Candidates:", "Bugs:"))
            for line in _outside_fences(text).splitlines()
        )
        out[tid] = ("partial", "") if deferred else ("full", "")
    return out


def coverage_problem(text: str, ids: list[str]) -> str | None:
    """Why the proposal text declares the coverage of `ids` wrongly, or None (merge gate).

    Every candidate needs one `Coverage: <id> full` or `Coverage: <id> partial: <what
    remains>` line, `partial` with a non-empty remainder. The undeclared fallback of
    `candidate_coverage` stays for hand-written and already merged proposals only.
    """
    declared = _declared_coverage(text)
    missing = [t for t in ids if t not in declared]
    if missing:
        return "coverage not declared for " + ", ".join(missing[:5])
    lines = _coverage_lines(text)
    for tid in ids:
        if len(lines[tid]) > 1:
            return f"coverage of {tid} is declared more than once"
        if not lines[tid][0][2]:
            return f"coverage of {tid} is not on a line of its own"
    for tid in ids:
        if lines[tid][0][0] == "full" and lines[tid][0][1]:
            return f"coverage of {tid} is full with a remainder"
        kind, rest = declared[tid]
        if kind not in ("full", "partial"):
            return f"coverage of {tid} is neither full nor partial"
        if kind == "partial" and not rest:
            return f"coverage of {tid} is partial without the part that remains"
    return None


def change_proposal_text(db: str, entry: dict) -> str | None:
    """The proposal of the merged change at the merge commit, read from the change folder or,
    when the change was archived, from its `archive/<date>-<name>` folder; None when unreadable
    (the caller must then treat every candidate as partial, see `candidate_coverage`)."""
    commit, key = entry.get("commit"), entry.get("change")
    if not (isinstance(commit, str) and OID_RE.fullmatch(commit) and isinstance(key, str)):
        return None
    folder = key.split(":", 1)[-1]
    if folder.startswith(("/", "-")) or ".." in folder.split("/"):
        return None

    def read(where: str) -> str | None:
        for name in ("proposal.md", "spec.md"):
            try:
                r = git("show", f"{commit}:{where}/{name}", cwd=repo_path(db), check=False)
            except OSError:
                continue
            if r.returncode == 0:
                return r.stdout or ""
        return None

    text = read(folder)
    if text is not None:
        return text
    try:
        change = flow.check_change_name(folder.rsplit("/", 1)[-1])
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
    return read(f"openspec/changes/archive/{found[-1]}") if found else None


def change_candidates(s, db: str, entry: dict) -> list[str]:
    """The candidate ids a finished change covers (ADR-0026 Decision 10); never free text."""
    name = entry.get("name")
    if name:
        for p in reversed(entry.get("proposed") or []):
            if isinstance(p, dict) and p.get("change") == name:
                cands = p.get("candidates", [])
                if not isinstance(cands, list):
                    return []
                return [
                    x
                    for x in cands
                    if isinstance(x, str) and _ID_OK.fullmatch(x) and not x.startswith("-")
                ]
    specs = s.get("specs") if isinstance(s, dict) else None
    rec = specs.get(entry.get("change")) if isinstance(specs, dict) else None
    return _hand_written(db, entry, rec) if isinstance(rec, dict) else []


def change_candidate_ids(s: dict, db: str, k: str) -> list[str]:
    """The ids `close-candidates` closes for the change of spec record `k` (ADR-0034 Decision 3).

    Reads plain state, never free text.
    """
    level = s.get("pipeline", {}).get(db) if isinstance(s.get("pipeline"), dict) else None
    proposed = level.get("proposed") if isinstance(level, dict) else None
    try:
        name = flow.check_change_name(k.rsplit("/", 1)[-1])
    except ValueError:
        name = None
    return change_candidates(
        s,
        db,
        {"change": k, "name": name, "proposed": proposed if isinstance(proposed, list) else []},
    )


def gate_test_ids(out: str) -> list[str]:
    """Test ids from pytest summary lines; display only, never an argument (REQ-6)."""
    ids: list[str] = []
    for m in _ID_LINE.finditer(out):
        tid = m.group(2)
        if tid.startswith("-") or not _ID_OK.fullmatch(tid) or tid in ids:
            continue
        ids.append(tid)
        if len(ids) == 10:
            break
    return ids


def finding_test_ids(why: str) -> list[str]:
    """Read at most ten safe ids from the finding's first line, never its cut tail."""
    line = next(iter(why.splitlines()), "")
    head = "Failing tests: "
    start = line.find(head)
    end = line.find(". Reproduce with: ", start + len(head)) if start >= 0 else -1
    if end < 0:
        return []
    ids: list[str] = []
    for tid in line[start + len(head) : end].split(", "):
        if not tid.startswith("-") and _ID_OK.fullmatch(tid):
            ids.append(tid)
            if len(ids) == 10:
                break
    return ids


def _stage_backends(db: str, stage: str) -> list[str]:
    """The backend names of a gate stage; `["shell"]` when the config has no such setting."""
    getter = getattr(C, "stage_backends", None)
    return getter(db, stage) if getter else ["shell"]


_COLLECTION_FAILURE = re.compile(
    r"Different tests were collected between|collection failure"
    r"|errors? during collection|ERROR collecting|worker 'gw\d+' crashed"
    r"|node down: Not properly terminated",
    re.IGNORECASE,
)


def collection_failure(out: str) -> str:
    """The marker of a gate failure that is no test failure (xdist collection mismatch, a
    collection error, a crashed worker), else "". A rerun cannot show it again (ny9l)."""
    m = _COLLECTION_FAILURE.search(out)
    return m.group(0) if m else ""


_WORKER_ID = re.compile(r"(?:^|::)gw\d+$")
_REPORT_READ_LIMIT = 8 * 1024 * 1024


def report_collection_failure(directory: str) -> str:
    """ "collection failure" when the JUnit report in `directory` has failures and every one is
    a worker id (`::gw3`) or says `collection failure`, else "". Never raises (ny9l)."""
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return ""
    return files_collection_failure([os.path.join(directory, n) for n in names])


def files_collection_failure(paths: Sequence[str]) -> str:
    """The same rule over the given JUnit files (non-`.xml`, links, oversize ones skipped)."""
    try:
        failing = 0
        for path in paths:
            if (
                not path.endswith(".xml")
                or os.path.islink(path)
                or not os.path.isfile(path)
                or os.path.getsize(path) > _REPORT_READ_LIMIT
            ):
                continue
            with open(path, "rb") as f:
                root = ET.fromstring(f.read())  # noqa: S314 (own report, size capped)
            for case in root.iter("testcase"):
                bad = [c for c in case if c.tag in ("failure", "error")]
                if not bad:
                    continue
                failing += 1
                label = f"{case.get('classname') or ''}::{case.get('name') or ''}"
                said = any("collection failure" in (c.get("message") or "") for c in bad)
                if not said and not _WORKER_ID.search(label):
                    return ""
        return "collection failure" if failing else ""
    except Exception:  # noqa: BLE001 - a report must not change the gate result
        return ""


def _failed(cmd: str, out: str, tail: str, why: str = "") -> str:
    """Gate failure finding: failing test ids (display only), the reproduce command, the tail."""
    ids = gate_test_ids(out)
    named = f" Failing tests: {', '.join(ids)}." if ids else ""
    why = why or collection_failure(out)
    cause = f" Collection problem, not a test failure ({why}); no rerun." if why else ""
    return f"Acceptance gate failed ({cmd}).{cause}{named} Reproduce with: {cmd}.\n{tail}"


class GateRun(NamedTuple):
    """One gate command run, handed to the `report` callback of `_execute_gate` (ADR-0022)."""

    rerun: bool  # False: the gate command; True: gate_rerun
    command: str
    start: datetime  # aware UTC, wall clock
    end: datetime
    seconds: float  # time.monotonic() difference
    outcome: str  # "passed" | "failed" | "timeout" | "env"
    more: bool  # a rerun follows this run
    peak_rss_mb: float | None = None  # measured by orch (REQ-273), never from agent output
    cpu_s: float | None = None
    gate_workers: int | None = None  # the profile of this run (ADR-0049), as asked for
    nice: int = 0
    cpus: int | None = None  # the CPUs orch could use when the gate started (ADR-0064)
    backend: str | None = None  # set for every run of a stage that is not ["shell"] (ADR-0079)
    steps: list[dict] | None = None  # the bounded steps of that run
    fallback_of: str | None = None  # the remote backend a `local` fallback stands for
    phases: list[dict] | None = None  # the phases the gate reported (ADR-0108), if any
    hang: dict | None = None  # {"idle_s", "after_s"} of a hung gate (REQ-540); outcome "timeout"
    idle_max_s: int | None = None  # longest stretch below the CPU threshold (local gates)
    flaky_tests: tuple[str, ...] = ()  # the first run's test ids; set only on a rerun (REQ-561)


_gate_hung_seen = threading.local()  # (idle_s, after_s) | None of the last backend run


def _hang_dict(hung: tuple[int, int] | None) -> dict | None:
    return None if hung is None else {"idle_s": hung[0], "after_s": hung[1]}


def _hang_why(cmd: str, hung: tuple[int, int], db: str, stage: str, ticket: str, out: str) -> str:
    """Log the hang and return the finding of a hung gate (REQ-540)."""
    from . import progress  # lazy: progress imports the journal readers

    expect = progress.estimate("gate", db, {"stage": stage, "outcome": "passed"})
    usually = "no estimate" if expect is None else f"usually {journal.duration_text(expect)}"
    if hung[0] == 0:  # a real hang has idle_s >= gate_hang_idle_s (>= 60): 0 is the rerun bound
        what = f"rerun still running after {hung[1]} s, past its bound ({usually})"
    else:
        what = f"no CPU for {hung[0]} s after {hung[1]} s ({usually})"
    log(f"{ticket or db}: {stage} gate hung: {what}")
    return f"Acceptance gate hung ({cmd}): {what}; last output:\n{out[-2500:]}"


def gate_request(
    db: str,
    path: str | Path,
    stage: str,
    selector: str,
    *,
    check: str = "",
    changed: tuple[str, ...] | None = None,
    tree: str = "",
    files: GateFiles | None = None,
    resources: bool = True,
) -> Request:
    """The `Request` of one gate stage for the backends (ADR-0079); shared by every gate path."""
    act = None
    if resources:
        from . import schedule  # lazy: agentcli must not import it (REQ-255)

        act = schedule.current()
        cpus = _safe(schedule.usable_cpus)
    return Request(
        repo=db,
        worktree=str(path),
        tree=tree,
        commit=_head(path),
        stage=stage,
        selector=selector,
        check=check,
        setup=C.repos[db].get("gate_setup", ""),
        changed=changed,
        report_dir=files.report if files is not None else "",
        env=dict(files.env) if files is not None else {},
        timeout_s=C.general.get("timeout_s", confkeys.default("general.timeout_s")),
        resources=(
            {
                "gate_workers": act.gate_workers,
                "nice": act.nice or 0,
                "cpus": cpus,
            }
            if act is not None
            else {}
        ),
        run_dir="",
        options={},
    )


def _execute_gate(
    db,
    cmd,
    path,
    report: Callable[[GateRun], None] | None = None,
    *,
    files: GateFiles | None = None,
    check: str = "",
    command: str | None = None,
    stage: str = "attempt",
    ticket: str = "",
    rerun: bool = True,
    backend_stage: str = "",
    changed: tuple[str, ...] | None = None,
    tree: str = "",
    info: dict[str, str] | None = None,
):
    """Run `cmd` through the gate shell, rerun once with `gate_rerun` (ADR-0013 Decision 3).

    Returns (ok, why, gate_kind, flaky); flaky is (first run's output tail, its test ids) when
    only the rerun passed, else None. `rerun=False` runs no `gate_rerun`. `report` is called
    after each run and never changes the return value (a failing `report` is logged and
    ignored). With `check`, the first run executes `command` (default `cmd`) after the check;
    `cmd` is the composed text for reports.

    A stage whose backends are not exactly `["shell"]` runs through `run_stage` instead
    (ADR-0079); `info` then gets `backend` (who ended the stage or passed flaky) and `extra`.
    `info["output"]` is the last 2500 characters of the output of the last run, on every path.
    """
    setup = C.repos[db].get("gate_setup", "")
    timeout = C.general.get("timeout_s", confkeys.default("general.timeout_s"))
    bstage = backend_stage or ("attempt" if stage == "attempt" else "base")
    if _stage_backends(db, bstage) != ["shell"]:
        request = gate_request(
            db,
            path,
            bstage,
            cmd if command is None else command,
            check=check,
            changed=changed,
            tree=tree,
            files=files,
        )
        done = run_stage(db, bstage, request, report, ticket=ticket, rerun=rerun, shown=cmd)
        if info is not None:
            info["backend"] = done.backend
            info["extra"] = done.extra
        ok, why, kind = _stage_verdict(done, cmd, request.selector, timeout, ticket, bstage, db)
        if info is not None:
            info["output"] = done.result.output[-2500:]
        flaky = None
        if ok and done.flaky is not None:
            if info is not None:
                info["backend"] = done.flaky[0]
            flaky = (done.flaky[1], list(done.flaky[2]))
        return ok, why, kind, flaky

    def once(command, rerun, more, check="", shown=None, first_ids=()):
        t0, m0 = journal.now(), time.monotonic()
        env = None
        if files is not None:
            env = dict(files.env)
            if rerun:
                env.pop("ORCH_GATE_REPORT", None)
        rc, out, setup_failed, check_failed = _gate_once(
            db,
            path,
            setup,
            command,
            timeout,
            env=env,
            check=check,
            stage="rerun" if rerun else stage,
            ticket=ticket,
        )
        if info is not None:
            info["output"] = out[-2500:]
        t0, m0 = _take_started((t0, m0))  # the wait for admission is not run time
        end, seconds = journal.now(), time.monotonic() - m0
        peak_rss_mb, cpu_s, phases = _take_readings()
        gate_workers, nice, cpus = _take_profile()
        idle_max_s, hung = _take_hang()
        hangs.append(hung)
        kind = None
        if rc is None:
            outcome = "timeout"
        elif rc == 0:
            outcome = "passed"
        else:
            kind = classify_gate(rc, out, shell=C.gate_shell[0], setup_failed=setup_failed)
            outcome = "env" if setup_failed or kind == "env" else "failed"
        if report is not None:
            try:
                report(
                    GateRun(
                        rerun,
                        command if shown is None else shown,
                        t0,
                        end,
                        seconds,
                        outcome,
                        more and outcome == "failed" and not check_failed,
                        peak_rss_mb,
                        cpu_s,
                        gate_workers,
                        nice,
                        cpus,
                        phases=phases,
                        hang=_hang_dict(hung) if outcome == "timeout" else None,
                        idle_max_s=idle_max_s,
                        flaky_tests=tuple(first_ids) if rerun else (),
                    )
                )
            except Exception as e:  # noqa: BLE001 - a report must not change the gate result
                log(f"gate: report failed: {type(e).__name__}")
        return rc, out, setup_failed, kind, check_failed

    hangs: list[tuple[int, int] | None] = []

    rerun_cmd = C.repos[db].get("gate_rerun", "")
    has_rerun = rerun and isinstance(rerun_cmd, str) and bool(rerun_cmd)
    rc, out, setup_failed, gate_kind, check_failed = once(
        cmd if command is None else command, False, has_rerun, check, cmd
    )
    if rc is None:
        if hangs and hangs[-1] is not None:
            return False, _hang_why(cmd, hangs[-1], db, stage, ticket, out), "code", None
        why = f"Acceptance gate timed out ({cmd}) after {timeout} s; last output:\n{out[-2500:]}"
        return False, why, "code", None
    if rc == 0:
        return True, "", "code", None
    if check_failed and gate_kind == "code":
        why = f"Attempt check failed ({check}). Reproduce with: {check}.\n{out[-2500:]}"
        return False, why, "code", None
    broken = collection_failure(out)
    if not broken and files is not None and files.report and gate_kind == "code":
        broken = report_collection_failure(files.report)
    if setup_failed or gate_kind != "code" or not has_rerun or broken:
        if setup_failed:
            return False, f"gate setup failed (exit {rc})\n{out[-2500:]}", gate_kind, None
        return False, _failed(cmd, out, out[-2500:], broken), gate_kind, None
    first = _failed(cmd, out, out[-1200:])
    rc2, out2, setup_failed2, kind2, _ = once(rerun_cmd, True, False, first_ids=gate_test_ids(out))
    if rc2 is None:
        if hangs[-1] is not None:
            return (
                False,
                f"{first}\n{_hang_why(rerun_cmd, hangs[-1], db, 'rerun', ticket, out2)}",
                "code",
                None,
            )
        return False, f"{first}\nRerun timed out ({rerun_cmd})", "code", None
    if rc2 == 0:
        return True, "", "code", (out[-2000:], gate_test_ids(out))
    if setup_failed2:
        return False, f"gate setup failed (exit {rc2})\n{out2[-2500:]}", kind2, None
    if kind2 != "code":
        return False, _failed(rerun_cmd, out2, out2[-2500:]), kind2, None
    return False, f"{first}\nRerun failed ({rerun_cmd}):\n{out2[-1200:]}", "code", None


def _stage_verdict(
    done: StageResult,
    cmd: str,
    selector: str,
    timeout: int,
    ticket: str,
    stage: str,
    db: str = "",
) -> tuple[bool, str, str]:
    """(ok, finding, gate_kind) of a backend stage (ADR-0079 Decision 9)."""
    res, name = done.result, done.backend
    out = res.output[-2500:]
    if res.status == "pass":
        return True, "", "code"
    if res.status == "timeout":
        hung = getattr(_gate_hung_seen, "value", None)
        _gate_hung_seen.value = None
        if hung is not None:
            work = {"attempt": "attempt", "release": "release"}.get(stage, "merge")
            return False, _hang_why(cmd, hung, db, work, ticket, out), "code"
        return (
            False,
            f"Acceptance gate timed out ({cmd}) after {timeout} s; last output:\n{out}",
            "code",
        )
    if res.status == "fail":
        if name == "shell":
            return False, _failed(cmd, res.output, out), "code"
        return False, finding(name, selector, res, ticket=ticket, stage=stage, tail=out), "code"
    return False, f"gate backend {name} gave {res.status}\n{out}", "env"


def gate_tree(path: str) -> str | None:
    """`git add -A` + `git write-tree` in path on a temporary index; None when either fails.

    The worktree's real index stays unchanged (ADR-0013 Decision 2); the temporary index lives
    in a per-run directory under `run_root()`, outside the worktree (ADR-0042).
    """
    with run_temp(run_root(), "index") as run_dir:
        return _gate_tree(path, None if run_dir is None else str(run_dir))


def _gate_tree(path: str, where: str | None) -> str | None:
    tmp = ""
    try:
        r = sh(["git", "rev-parse", "--git-path", "index"], cwd=path, check=False)
        idx = r.stdout.strip()
        if r.returncode or not idx:
            return None
        fd, tmp = tempfile.mkstemp(prefix="orch-gate-index-", dir=where)
        os.close(fd)
        src = os.path.join(path, idx)
        if os.path.exists(src):
            shutil.copyfile(src, tmp)
        else:
            os.unlink(tmp)  # no index yet: git creates the file itself
        env = {"GIT_INDEX_FILE": tmp}
        if sh(["git", "add", "-A"], cwd=path, check=False, extra_env=env).returncode:
            return None
        r = sh(["git", "write-tree"], cwd=path, check=False, extra_env=env)
        tree = r.stdout.strip()
        return tree if not r.returncode and tree else None
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        if tmp:
            try:
                Path(tmp).unlink(missing_ok=True)
            except OSError as e:
                log(f"gate index copy not removed: {e}")


def gate_fingerprint(
    setup: str, command: str, scope: str = "full", backends: Sequence[str] | None = None
) -> str:
    """SHA-256 hex of the JSON list [*gate_shell, setup, command] (REQ-46).

    "integration" is appended to the list for scope "integration" only, so an integration pass
    is never reused by another scope and every full or attempt record stays valid. `backends`
    (name and fingerprint pairs of a stage that is not `["shell"]`, ADR-0079 Decision 5) adds
    the suffix `"backends", *backends`; without it the list is as before.
    """
    parts = [*C.gate_shell, setup, command]
    if scope == "integration":
        parts.append("integration")
    if backends is not None:
        parts += ["backends", *backends]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def _head(path: str | Path, rev: str = "HEAD") -> str:
    """`git rev-parse <rev>` in path; "" on any failure."""
    try:
        r = sh(["git", "rev-parse", rev], cwd=path, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if not r.returncode else ""


def note_gate_commit(st: dict, path: str) -> None:
    """Fill the commit of a fresh gate_ok and a passed last_gate record from HEAD."""
    head = None
    rec = st.get("gate_ok")
    if isinstance(rec, dict) and rec.get("commit") == "":
        head = rec["commit"] = _head(path)
    last = st.get("last_gate")
    if isinstance(last, dict) and last.get("passed") is True and last.get("commit") == "":
        last["commit"] = _head(path) if head is None else head


def gate_result(st: dict) -> str:
    """One of the three wordings of ADR-0013 Decision 5 from st.get("last_gate")."""
    last = st.get("last_gate")
    none = "No acceptance gate ran for this ticket (role without tests or repo without a gate)."
    if not isinstance(last, dict):
        return none
    if not {"command", "commit", "passed", "rerun"} <= last.keys():
        return none
    cmd, commit, rerun = last["command"], last["commit"], last["rerun"]
    if not isinstance(cmd, str) or not cmd or not isinstance(commit, str) or not commit:
        return none
    if last["passed"] is not True or not isinstance(rerun, bool):
        return none
    short = commit[:7]
    if rerun is True:
        return (
            f"Acceptance gate: `{cmd}` passed on rerun after a failure on {short} "
            "(see the flaky-tests ticket)."
        )
    return f"Acceptance gate: `{cmd}` passed on {short}."


def _record_flaky(db, i, cmd, tail1, ids, st=None):
    """Log, emit `gate_flaky` and note a gate that passed only on its rerun (REQ-51).

    Names the first run's test ids (display only). Runs after the verdict is fixed; nothing here
    can change it.
    """
    tid = i.get("id")
    names = ", ".join(ids) or "names not found"
    log(f"{tid}: gate flaky: {names} ({cmd})")
    if isinstance(st, dict):
        st.setdefault("history", []).append(f"Gate flaky: {names} ({cmd})")
        n = st.get("flaky_gates", 0)
        st["flaky_gates"] = (n if isinstance(n, int) and not isinstance(n, bool) else 0) + 1
    emit("gate_flaky", db=db, ticket=i, command=cmd, output=tail1, tests=list(ids))
    notify_event(
        "gate-flaky",
        f"{ticket_text(db, str(tid), i.get('title'))}: gate flaky, {len(ids)} test(s)",
        db=db,
        subject=key(db, str(tid)),
    )
    try:
        flaky_note(db, i["id"], cmd, tail1, tests=ids)
    except Exception as e:  # noqa: BLE001
        log(f"{tid}: could not record flaky gate: {e}")


def _safe(fn: Callable[[], Any]) -> Any:
    """`fn()`, or None when it raises: a host reading never fails a gate (ADR-0064)."""
    try:
        return fn()
    except Exception:  # noqa: BLE001
        return None


def _journal_gate(*, cpus: int | None = None, **fields) -> None:
    """journal.append_gate that can never raise into the gate (ADR-0022 Decision 1).

    Adds `host`, `cpu_model` and `mem_mb` of `schedule.host_info()` (ADR-0064).
    """
    try:
        from . import schedule  # lazy: agentcli must not import it (REQ-255)

        info = _safe(schedule.host_info)
        journal.append_gate(
            cpus=cpus,
            host=getattr(info, "host", None),
            cpu_model=getattr(info, "cpu_model", None),
            mem_mb=getattr(info, "mem_mb", None),
            **fields,
        )
    except Exception as e:  # noqa: BLE001
        log(f"journal: gate line failed: {type(e).__name__}")


def _journal_discarded(**fields) -> None:
    """journal.append_gate_discarded that can never raise into the merge."""
    try:
        journal.append_gate_discarded(**fields)
    except Exception as e:  # noqa: BLE001
        log(f"journal: discarded gate line failed: {type(e).__name__}")


class GatePlan(NamedTuple):
    """What a gate stage runs: the command, its selection and the changed paths it used."""

    selected: str  # the selector: the command without the attempt check
    check: str
    cmd: str  # the composed text, `<check> && <selected>`
    stage: str  # the stage name of rules and backends: attempt, integration, base or release
    scope: str
    paths: tuple[str, ...] | None
    by_rules: bool
    names: tuple[str, ...] | None
    note: str


def gate_plan(
    db: str, i: dict, path: str | Path, *, merge: bool, scope: str, changed_base: str | None
) -> GatePlan:
    """Choose the command of a gate (run_gate and `orch gate run` share it)."""
    if merge and scope not in ("integration", "full"):
        raise ValueError(f"unknown gate scope: {scope!r}")
    scope = scope if merge else "attempt"
    selected = _selected_cmd(i, db, merge=merge, scope=scope)
    check = "" if merge or not selected else attempt_check(db)
    cmd = f"{check} && {selected}" if check else selected
    rule_stage = "attempt" if not merge else ("integration" if scope == "integration" else "base")
    rules = C.repos[db].get("gate_rules") or []
    paths: tuple[str, ...] | None = _NOT_COMPUTED
    by_rules = False
    rule_names: tuple[str, ...] | None = None
    rule_note = ""
    if any(rule_stage in r.get("stages", GATE_STAGES) for r in rules) and (
        merge or gate_command(i) is None
    ):
        paths = () if changed_base == "" else changed_paths(str(path), changed_base)
        choice = choose_rules(rules, rule_stage, paths)
        if choice.command:
            by_rules = True
            rule_names = tuple(choice.names)
            selected = choice.command
            check = "" if merge else attempt_check(db)
            cmd = f"{check} && {selected}" if check else selected
            rule_note = (
                f"gate rules {', '.join(choice.names)} chosen for {len(paths or ())} changed paths"
            )
        elif choice.reason:
            rule_note = f"gate rules not used: {choice.reason}"
    return GatePlan(selected, check, cmd, rule_stage, scope, paths, by_rules, rule_names, rule_note)


def _journal_run(
    run: GateRun,
    *,
    db: str,
    ticket: str,
    stage: str,
    scope: str,
    tests: object = None,
    rules: Sequence[str] | None = None,
) -> None:
    """Journal one gate run: the one rule for every gate, a rerun is stage "rerun" with
    `rerun_of` the stage it reruns."""
    _journal_gate(
        ticket=ticket,
        repo=db,
        stage="rerun" if run.rerun else stage,
        rerun_of=stage if run.rerun else None,
        command=run.command,
        start=run.start,
        end=run.end,
        duration_s=run.seconds,
        outcome=run.outcome,
        flaky=run.rerun and run.outcome == "passed",
        scope=scope,
        tests=tests if isinstance(tests, dict) else None,
        peak_rss_mb=run.peak_rss_mb,
        cpu_s=run.cpu_s,
        gate_workers=run.gate_workers,
        nice=run.nice,
        cpus=run.cpus,
        rules=rules if not run.rerun else None,
        backend=run.backend,
        steps=run.steps if run.backend is not None else None,
        fallback_of=run.fallback_of,
        phases=run.phases,
        hang=run.hang,
        idle_max_s=run.idle_max_s,
        flaky_tests=run.flaky_tests,
    )


def run_gate(
    db, i, path, merge=False, st=None, *, scope: str = "full", changed_base: str | None = None
):
    """Run the acceptance gate. Returns (ok, why, gate_kind).

    gate_kind is "env" for environment/infra failures or "code" for test failures.
    Callers use gate_kind to route env failures to needs_human without counting an attempt.
    A failing `gate_setup` is reported through a temp ORCH_GATE_STATUS file and is "env".
    With `st`, a gate that passed on the same tree and command is skipped and a green run is
    recorded in st["gate_ok"] (ADR-0013 Decisions 2 and 6).
    `scope` and `changed_base` apply to merge gates only; an attempt gate is always scope
    "attempt". A merge scope other than "integration" or "full" raises ValueError.
    `changed_base` names the ref the changed-paths file (ORCH_GATE_CHANGED, merge gates only)
    and the choice by `gate_rules` are taken against (ADR-0061); an attempt gate gets no file.
    """
    plan = gate_plan(db, i, path, merge=merge, scope=scope, changed_base=changed_base)
    scope = plan.scope
    selected, check, cmd, rule_stage = plan.selected, plan.check, plan.cmd, plan.stage
    paths, by_rules, rule_names, rule_note = plan.paths, plan.by_rules, plan.names, plan.note
    track = st is not None and not merge
    plain = _stage_backends(db, rule_stage) == ["shell"]
    remote = any(
        issubclass(cls, RemoteBackend)
        for cls in (hooks.GATE_BACKENDS.get(n) for n in _stage_backends(db, rule_stage))
        if cls is not None
    )

    def last(ok, rerun=False):
        if track:
            st["last_gate"] = {"command": cmd or "", "commit": "", "passed": ok, "rerun": rerun}

    if not cmd:
        last(True)
        return True, "", "code"
    tid = i.get("id")
    stage = "merge" if merge else "attempt"
    own = None if merge or by_rules else gate_command(i)
    from_field = own is not None and own[1] == "field"
    started = f"{tid}: {stage} gate started" + (" (gate command from field)" if from_field else "")
    words = {"passed": "passed", "failed": "failed", "timeout": "timed out", "env": "failed (env)"}

    gate_report: list[str] = []

    def report(run: GateRun) -> None:
        tests = None
        if merge and not run.rerun and gate_report:
            try:
                tests, problem = journal.junit_summary(Path(gate_report[0]))
            except Exception:  # noqa: BLE001 - a report must not change the gate result
                tests, problem = None, "failed"
            if problem:
                log(f"{tid}: gate report: {problem}")
        text = f"{words[run.outcome]} in {round(run.seconds)} s"
        if run.rerun:
            log(f"{tid}: {stage} gate rerun {text}")
        else:
            log(f"{tid}: {stage} gate {text}" + (", rerun started" if run.more else ""))
        _journal_run(
            run,
            db=db,
            ticket=str(tid),
            stage=stage,
            scope=scope,
            tests=tests,
            rules=rule_names,
        )

    info: dict[str, str] = {}
    tree: str | None = None

    def stage_changed() -> tuple[str, ...] | None:
        if not merge or plain:
            return None
        if paths is not _NOT_COMPUTED:
            return paths
        return () if changed_base == "" else changed_paths(path, changed_base)

    def noted() -> str:
        name = info.get("backend", "shell")
        return cmd if name == "shell" else f"{cmd} [backend {name}]"

    def execute():
        try:
            files = gate_files(
                path, scope, changed=merge, changed_base=changed_base, report=merge, paths=paths
            )
        except OSError as e:
            return [False, f"gate data files not created: {e}", "env", None]
        gate_report[:] = [files.report] if files.report else []
        try:
            return _execute_gate(
                db,
                cmd,
                path,
                report,
                files=files,
                check=check,
                command=selected,
                stage=stage,
                ticket=str(tid),
                rerun=not by_rules,
                backend_stage=rule_stage,
                changed=stage_changed(),
                tree=tree or "",
                info=info,
            )
        finally:
            remove_gate_files(files)

    if rule_note:
        log(f"{tid}: {rule_note}")
    if st is None:
        log(started)
        *result, flaky = execute()
        result = tuple(result)
        if flaky is not None:
            _record_flaky(db, i, noted(), *flaky)
        return result
    tree = gate_tree(path)
    head_tree = _head(path, "HEAD^{tree}") if merge and tree else ""
    if merge and tree != head_tree:
        tree = None
    setup = C.repos[db].get("gate_setup", "")
    fp: str | None = gate_fingerprint(setup, cmd, scope)
    extra = ""
    if not plain:
        probe = gate_request(
            db,
            path,
            rule_stage,
            selected,
            check=check,
            changed=stage_changed(),
            tree=tree or "",
            resources=False,
        )
        parts = stage_fingerprints(db, rule_stage, probe)
        if parts is None:
            fp = None  # a backend that cannot fingerprint disables reuse for this gate
        else:
            fp = gate_fingerprint(setup, cmd, scope, parts)
            extra = "|".join(parts[1::2])
    rec = st.get("gate_ok")
    if (
        tree
        and fp is not None
        and C.repos[db].get("reuse_gate_results", True) is not False
        and isinstance(rec, dict)
        and rec.get("tree") == tree
        and rec.get("fingerprint") == fp
        and (plain or not rec.get("extra") or rec.get("extra") == extra)
        and (not remote or rec.get("commit") == _head(path))
    ):
        log(
            f"{i.get('id')}: gate skipped, passed on {rec.get('commit')} "
            "with the same tree and command"
        )
        at = journal.now()
        from . import schedule  # lazy: agentcli must not import it (REQ-255)

        reused = schedule.current()
        _journal_gate(
            ticket=str(tid),
            repo=db,
            stage=stage,
            rerun_of=None,
            command=cmd,
            start=at,
            end=at,
            duration_s=None,
            outcome="reused",
            flaky=False,
            scope=scope,
            resources=False,
            gate_workers=reused.gate_workers,
            nice=reused.nice or 0,
            cpus=_safe(schedule.usable_cpus),
            rules=rule_names,
        )
        last(True)
        return True, "", "code"
    log(started)
    *result, flaky = execute()
    result = tuple(result)
    last(result[0], rerun=flaky is not None)
    if flaky is not None:
        tail1, ids = flaky
        _record_flaky(db, i, noted(), tail1, ids, st)
    elif result[0] and tree and fp is not None and (merge or gate_tree(path) == tree):
        st["gate_ok"] = {
            "tree": tree,
            "fingerprint": fp,
            "command": cmd,
            "commit": _head(path) if merge or remote else "",
            "rerun": False,
        }
        if info.get("extra"):
            st["gate_ok"]["extra"] = info["extra"]
    return result


class Replay(NamedTuple):
    """One `run_stage` call of `replay_gate`: the runs it reported and what it decided."""

    runs: list[GateRun]
    done: StageResult


def replay_gate(
    db: str,
    i: dict,
    path: str | Path,
    stage: str,
    backends: Sequence[Sequence[str]],
    *,
    ticket: str = "",
) -> list[Replay] | None:
    """Run the gate of `stage` as orch would, once per entry of `backends` (`orch gate run`).

    The request is built as `run_gate` and `release_gate` build it. Each entry is the ordered
    backend list of one `run_stage` call. Nothing is journalled, no admission slot is taken, and
    nothing is retried. None when the stage has no gate command.
    """
    merge = stage != "attempt"
    if stage == "release":
        cmd = test_cmd({}, db, merge=True)
        plan = GatePlan(cmd, "", cmd, "release", "full", (), False, None, "")
        base: str | None = ""
    else:
        base = f"refs/heads/{base_of(db)}"
        scope = "integration" if stage == "integration" else "full"
        plan = gate_plan(db, i, path, merge=merge, scope=scope, changed_base=base)
    if not plan.cmd:
        return None
    path = str(path)
    files = gate_files(
        path, plan.scope, changed=merge, changed_base=base, report=merge, paths=plan.paths
    )
    out: list[Replay] = []
    try:
        changed = None
        if merge:
            changed = plan.paths if plan.paths is not _NOT_COMPUTED else changed_paths(path, base)
        request = gate_request(
            db,
            path,
            plan.stage,
            plan.selected,
            check=plan.check,
            changed=changed,
            tree=gate_tree(path) or "",
            files=files,
        )
        for names in backends:
            runs: list[GateRun] = []
            done = run_stage(
                db,
                plan.stage,
                request,
                runs.append,
                ticket=ticket,
                rerun=False,
                shown=plan.cmd,
                backends=list(names),
                admit=False,
            )
            out.append(Replay(runs, done))
    finally:
        remove_gate_files(files)
    return out


MERGE_HOLD_KINDS = frozenset({"env", "checkout", "children", "proposal"})
MERGE_WAIT_KINDS = frozenset({"moved", "change", "approval-moved"})


def checkouts_of(db: str, target: str) -> list[Path]:
    """Find target checkouts from Git's worktree registry, never from directory guesses."""
    r = git("worktree", "list", "--porcelain", "-z", cwd=repo_path(db), check=False)
    if r.returncode:
        raise RuntimeError(f"git worktree list failed: {r.stderr[-300:]}")
    paths: list[Path] = []
    for block in r.stdout.split("\0\0"):
        lines = block.split("\0")
        if "bare" in lines or "detached" in lines:
            continue
        if f"branch refs/heads/{target}" in lines:
            paths.extend(Path(line[9:]) for line in lines if line.startswith("worktree "))
    return paths


def parse_id_lines(stdout: str, prefix: str) -> dict[str, set[IdNumber]]:
    """Parse grep output into the distinct bounded numbers per ref."""
    found: dict[str, set[IdNumber]] = {}
    token = re.compile(
        rf"(?:[A-Za-z0-9_]*\x1b\[[0-?]*[ -/]*[@-~]|\x1b\[[0-?]*[ -/]*[@-~])?"
        rf"{re.escape(prefix)}(\d+)"
    )
    for line in stdout.splitlines():
        location, sep, match = line.rpartition(":")
        ref, ref_sep, _ = location.partition(":")
        if not sep or not ref_sep:
            continue
        id_match = token.fullmatch(match)
        if id_match is None:
            continue
        digits = id_match[1]
        if re.fullmatch(r"\d{1,6}", digits) is None:
            continue
        found.setdefault(ref, set()).add(IdNumber(int(digits), len(digits)))
    return found


def adr_file_number(path: str) -> IdNumber | None:
    """The bounded leading number of an ADR file name, if any."""
    match = re.match(r"(\d{1,6})(?!\d)", PurePosixPath(path).name)
    return IdNumber(int(match[1]), len(match[1])) if match else None


def id_scan(db: str, prefix: str) -> dict[str, set[IdNumber]]:
    """Scan every local head in the configured id paths, outside the state lock."""
    repo = C.repos[db]
    paths = [
        p for p in (repo.get("adr_dir"), repo.get("security_dir"), repo.get("decisions_file")) if p
    ]
    if not paths:
        raise ValueError(f"repo {db} configures no adr_dir, security_dir or decisions_file")
    cwd = ref_dir(db)

    def read(*args: str) -> str:
        result = git(*args, cwd=cwd, check=False)
        if result.returncode != 0 and not (args[0] == "grep" and result.returncode == 1):
            raise RuntimeError(
                f"ids: cannot read the branches of {db}: "
                f"{flow.one_line(approval.clean(result.stderr), 200)}"
            )
        return result.stdout if result.returncode == 0 else ""

    refs = read("for-each-ref", "--format=%(refname)", "refs/heads/").splitlines()
    if not refs:
        return {}
    found = parse_id_lines(
        read(
            "grep",
            "-o",
            "-E",
            "-e",
            f"(\x1b\\[[0-?]*[ -/]*[@-~])?[A-Za-z0-9_]*{prefix}[0-9]+[A-Za-z0-9_]*",
            *refs,
            "--",
            *paths,
        ),
        prefix,
    )
    if prefix == "ADR-" and repo.get("adr_dir"):
        for line in read("grep", "-l", "-e", "", *refs, "--", repo["adr_dir"]).splitlines():
            ref, sep, path = line.partition(":")
            number = adr_file_number(path) if sep else None
            if number is not None:
                found.setdefault(ref, set()).add(number)
    return found


def ref_dir(db: str) -> Path:
    """Directory for ref-only git calls: the git dir, so the main checkout is never a cwd."""
    git_dir = Path(repo_path(db)) / ".git"
    return git_dir if git_dir.is_dir() else Path(repo_path(db))


_branch_locks: dict[tuple[str, str], threading.Lock] = {}
_branch_locks_guard = threading.Lock()


def _branch_lock(db: str, branch: str) -> threading.Lock:
    """In-process lock of one (repo, branch); innermost, never held while taking another lock.

    It only orders threads of this process; the compare-and-swap of `_move_branch` still guards
    against moves by other processes."""
    key = (str(repo_path(db)), branch)
    with _branch_locks_guard:
        return _branch_locks.setdefault(key, threading.Lock())


def _move_branch(
    db: str,
    target: str,
    new: str,
    old: str,
    *,
    allowed: Callable[[str], bool],
    msg: str = "",
) -> tuple[bool, str, str]:
    """Move a target by compare-and-swap or a clean checkout's fast-forward.

    The single mover (ADR-0019): it refuses, with kind "refused", any target `allowed` rejects
    (`movable`, `release_movable` or the release branch of one release)."""
    if not target or not allowed(target):
        return False, "refused", f"{target} is not a branch orch may move in {db}."
    try:
        checkouts = checkouts_of(db, target)
    except RuntimeError as e:
        return False, "env", str(e)
    ref = f"refs/heads/{target}"
    moved = f"target moved: {target} changed from {old[:12]} while moving to {new[:12]}"
    if not checkouts:
        r = git("update-ref", "-m", msg, ref, new, old, cwd=ref_dir(db), check=False)
        if r.returncode:
            return False, "conflict", moved
    elif len(checkouts) > 1:
        paths = ", ".join(str(path) for path in checkouts)
        return False, "checkout", f"{target} is checked out in more than one working copy: {paths}."
    else:
        path = checkouts[0]
        if not path.is_dir():
            return (
                False,
                "checkout",
                f"{path} has {target} checked out but does not exist; run git worktree prune.",
            )
        r = git("status", "--porcelain", "--untracked-files=no", cwd=path, check=False)
        if r.returncode:
            return False, "env", f"git status failed: {r.stderr[-300:]}"
        if r.stdout.strip():
            return False, "checkout", f"{path} has {target} checked out with uncommitted changes."
        r = git("merge", "--ff-only", new, cwd=path, check=False)
        if r.returncode:
            return (
                False,
                "checkout",
                f"Fast-forward of {path} to the merge failed: {r.stderr[-300:]}",
            )
        r = git("rev-parse", ref, cwd=ref_dir(db), check=False)
        if r.returncode or r.stdout.strip() != new:
            return False, "conflict", moved
    return True, "", ""


def _worktree_of(s: dict, db: str, i: dict, base: str | None) -> tuple[Path, str]:
    """`worktree` for the ticket's record: the branch it chose is written back."""
    repo = ticket_repo(s)
    rec = repo.ticket(db, i["id"])
    st: dict[str, Any] = {"branch": rec.branch}
    try:
        return worktree(db, i, st, base=base)
    finally:
        if st.get("branch") != rec.branch:
            repo.put(rec.evolve(branch=st.get("branch")))


def _gate_of(s: dict, db: str, tid: str, i: dict, path: Any, **kwargs: Any) -> tuple:
    """`run_gate` with the ticket's gate fields; what the gate recorded is written back."""
    repo = ticket_repo(s)
    rec = repo.ticket(db, tid)
    names = ("gate_ok", "last_gate", "history", "flaky_gates")
    st = {n: _thaw(getattr(rec, n)) for n in names}
    try:
        return run_gate(db, i, path, st=st, **kwargs)
    finally:
        changes = {n: st[n] for n in names if st[n] != _thaw(getattr(rec, n))}
        if changes:
            repo.put(rec.evolve(**changes))


def review_trailers(rec: TicketRecord) -> tuple[str, ...]:
    """(f"Reviewed-by: {coauthor}",) when the record's `review_tool` is a configured tool with
    a non-empty coauthor; () otherwise."""
    tool = rec.review_tool
    if not isinstance(tool, str) or tool not in C.tools:
        return ()
    coauthor = C.tools[tool].get("coauthor")
    if not isinstance(coauthor, str) or not coauthor:
        return ()
    return (f"Reviewed-by: {coauthor}",)


def merge_into(
    db: str,
    branch: str,
    target: str,
    *,
    allowed: Callable[[str], bool],
    trailers: tuple[str, ...] = (),
) -> tuple[bool, str, str]:
    """Build a merge without a working copy; return (ok, kind, why).

    Precondition: ensure_base against target returned "ok" or "merged".
    `trailers` are appended to the message after one blank line; a malformed one is dropped.
    `allowed` says which targets may be moved; any other target is refused (kind "refused").
    """
    kept = [t for t in trailers if isinstance(t, str) and t and not _bad_chars(t)]
    if len(kept) != len(trailers):
        log(f"{branch}: dropped a malformed merge trailer")
    with _branch_lock(db, target):
        return _merge_into_locked(db, branch, target, kept, allowed)


def _merge_into_locked(
    db: str, branch: str, target: str, kept: list[str], allowed: Callable[[str], bool]
) -> tuple[bool, str, str]:
    if not target or not allowed(target):
        return False, "refused", f"{target} is not a branch orch may move in {db}."
    rp = ref_dir(db)
    commits = []
    for name in (target, branch):
        r = git("rev-parse", "--verify", f"refs/heads/{name}^{{commit}}", cwd=rp, check=False)
        if r.returncode:
            return False, "env", f"Branch {name} not found in {db}."
        commits.append(r.stdout.strip())
    old, head = commits
    if git("merge-base", "--is-ancestor", old, head, cwd=rp, check=False).returncode:
        return (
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
        return False, "env", f"git commit-tree failed: {r.stderr[-300:]}"
    return _move_branch(
        db, target, r.stdout.strip(), old, allowed=allowed, msg=f"orch: merge {branch}"
    )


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


def decided_tip(s: dict, db: str, tid: str) -> str:
    """The tip of the stored approval decision, "" when there is no valid entry."""
    entry = approval.stored(s, db, tid)
    tip = entry["fingerprint"].get("tip") if entry else ""
    return tip if isinstance(tip, str) else ""


def do_merge(db, tid, s, target=None, *, decided: str | None = None, approved: bool = False):
    """Bring the branch up to date, re-run the gate, merge it into the base branch.

    The merge is built by `merge_into`, never in the main checkout (ADR-0019). A target that
    moved meanwhile goes back to ensure_base once; a second move returns "moved".
    `target` is the branch to merge into; callers that decide on approval pass the value they
    computed with `ticket_base`, so the decision and the merge use the same target.
    Returns (ok, why, kind) with kind in
    {conflict, gate, env, checkout, children, moved, ""}. Open sub-tickets are checked first.
    `decided` is set for an automatic merge under "policy": only that tip or orch's own base
    merge on it is merged, any other head returns "moved" so the next pass decides again (REQ-130).
    `approved` marks a human approval (ADR-0030): it needs `decided`, and a head other than the
    approved one returns "approval-moved" instead.
    """
    if approved and decided is None:
        raise ValueError("an approved merge needs the approved tip (decided).")
    i = issue(db, tid)
    ticket_repo(s).ticket(db, tid)  # the entry exists, as the repository created it
    ce = change_epic(db, tid, s)
    if ce is not None:
        target = base_of(db)
    elif target is None:
        target = ticket_base(db, i, s)
    if not movable(db, target, s):
        raise ValueError(f"{target} is not a branch orch may move in {db}.")
    if ce is not None:
        ct = ce[1].get("conflict_ticket")
        # before the children check (ADR-0038 Decision 9); an unknown status keeps the wait
        if ct and (_ticket(db, ct) or {}).get("status") != "closed":
            why = f"Change {ce[0]} is resolving a base conflict in {ct}; the merge waits."
            return False, why, "change"
    kids = open_descendants(tid, open_issues(db))
    if kids:
        return False, f"Open sub-tickets: {', '.join(kids)}. Close them before merging.", "children"
    if ce is not None:
        err = _prepare_decision(s, db, tid, i, "base")
        if err is not None:
            return False, err, "env"
        return _merge_change(db, tid, s, i, *ce, decided=decided, approved=approved)
    found = change_of(db, tid, s, held=True)
    # the resolution ticket's own merge ends the conflict, so the hold and the base sync, which
    # would only report that conflict again, do not apply to it (ADR-0038 Decision 3)
    resolving = found is not None and resolution_of(db, tid, s) is not None
    if found is not None:
        k, rec = found
        if rec.get("blocked") or (rec.get("conflict") and not resolving):
            return False, f"Change {k} is held; the merge waits.", "change"
    if found is not None and not resolving:
        state_ = sync_integration(db, k, rec)[0]
        if state_ in ("conflict", "retry"):
            return (
                False,
                f"Merging {base_of(db)} into {target} did not finish ({state_}).",
                "change" if state_ == "conflict" else "moved",
            )
    scope = "integration" if found is not None and target != base_of(db) else "full"
    path, branch = _worktree_of(s, db, i, target)
    rp = ref_dir(db)
    outside = _proposal_outside(db, tid, s, target, branch)
    if outside is not None:
        return False, outside, "proposal"  # held with needs-human by route_merge_failure
    uncovered = _proposal_coverage(db, tid, s, branch)
    if uncovered is not None:
        return False, uncovered, "proposal"
    accepted = {decided} if decided is not None else None
    dscope = "base"
    if ticket_repo(s).ticket(db, tid).decision:
        if found is not None and target != base_of(db):
            dscope = f"change:{PurePosixPath(k.split(':', 1)[1]).name}"
            if not change_value_ok(dscope[7:]):
                return False, "decision record not created: invalid change name", "env"
        err = _prepare_decision(s, db, tid, i, dscope)
        if err is not None:
            return False, err, "env"
    for attempt in range(2):
        # ensure_base, not sync_with_base: a dirty worktree is refused, never skipped.
        state_, paths = ensure_base(db, path, base=target)
        if state_ == "conflict":
            why = (
                f"Merging {target} into {branch} conflicts in: {paths_text(paths)}. "
                "Merge it and resolve the conflicts."
            )
            return False, why, "conflict"
        # Pin the head the gate runs on; the branch ref must still be there afterwards (REQ-101).
        pinned = _head(path)
        if accepted is not None:
            if state_ == "merged" and _base_merge_on(rp, pinned, accepted, target):
                accepted.add(pinned)
            if pinned not in accepted:
                if approved:
                    why = f"{branch} moved after the approval; run orch approve again."
                    return False, why, "approval-moved"
                why = f"{branch} moved after the approval decision; it is decided again."
                return False, why, "moved"
        ok, why, gate_kind = _gate_of(
            s, db, tid, i, path, merge=True, scope=scope, changed_base=f"refs/heads/{target}"
        )
        if not ok:
            kind = "env" if gate_kind == "env" else "gate"
            return False, f"After merging {target}: {why}", kind
        if not pinned or _head(rp, f"refs/heads/{branch}") != pinned:
            return False, f"{branch} changed while the merge gate ran.", "moved"
        ok, kind, why = merge_into(
            db,
            branch,
            target,
            allowed=lambda b: movable(db, b, s),
            trailers=review_trailers(ticket_repo(s).ticket(db, tid)),
        )
        if ok:
            break
        if kind == "conflict":
            moved_to = _head(rp, f"refs/heads/{target}")
            reason = f"{target} moved to {moved_to[:12]}"
            _journal_discarded(
                ticket=str(tid), repo=db, target=target, commit=moved_to, reason=reason
            )
            if attempt == 0:
                log(f"{tid}: merge gate passed, but {reason}; updating the branch and gating again")
                continue
            log(f"{tid}: merge gate passed, but {reason} again; the merge waits")
        return False, why, "moved" if kind == "conflict" else kind
    if _after_merge(
        db, tid, i, branch, target, s=s, dscope=dscope, close_reason=f"Merged into {target}",
        change_key=k if found is not None else None,
    ):  # fmt: skip
        _finish_replan(db, tid, s, target)
    remove_worktree(db, tid, branch)
    return True, "", ""


def _merged_into(rp, branch: str, target: str) -> bool:
    """True when `merge_into` merged `branch`: its tip is a non-first parent of a merge commit
    on `target` above the tip. A branch nothing was merged from never counts."""
    tip = _head(str(rp), f"refs/heads/{branch}")
    if not tip:
        return False
    r = git(
        "rev-list", "--merges", "--parents", "--ancestry-path", f"{tip}..refs/heads/{target}",
        cwd=rp, check=False,
    )  # fmt: skip
    return r.returncode == 0 and any(tip in ln.split()[2:] for ln in r.stdout.splitlines())


def finish_merged(db: str, tid: str, s: dict) -> bool:
    """Crash recovery: close a ticket whose branch `merge_into` already merged into its target.

    The source and target are those of `do_merge`: a pending change epic merges its integration
    branch into the base, any other ticket its branch into `ticket_base`. Runs the post-merge
    bookkeeping; False when nothing was merged or the close failed, so the caller reopens the
    ticket as before.
    """
    i = issue(db, tid)
    if not i or i.get("status") == "closed":
        return False
    rp = ref_dir(db)
    ce = change_epic(db, tid, s)
    if ce is not None:
        k, rec = ce
        name = rec.get("integration_branch") or integration_branch(k, rec)
        if not _merged_into(rp, name, base_of(db)):
            return False
        return _finish_change_merge(db, tid, s, i, k, rec, name, base_of(db), what="recovered: ")
    branch = ticket_repo(s).ticket(db, tid).branch or branch_name(i)
    target = ticket_base(db, i, s)
    if not _merged_into(rp, branch, target):
        return False
    dscope = "base"
    found = change_of(db, tid, s, held=True)
    if found is not None and target != base_of(db):
        dscope = f"change:{PurePosixPath(found[0].split(':', 1)[1]).name}"
    if not _after_merge(
        db, tid, i, branch, target, s=s, dscope=dscope, close_reason=f"Merged into {target}",
        change_key=found[0] if found is not None else None, what="recovered: ",
    ):  # fmt: skip
        return False
    _finish_replan(db, tid, s, target)
    remove_worktree(db, tid, branch)
    return True


def _prepare_decision(s: dict, db: str, tid: str, i: dict, dscope: str) -> str | None:
    """Create the ticket's decision record before a merge; the error text, or None."""
    repo = ticket_repo(s)
    rec = repo.ticket(db, tid)
    if not rec.decision:
        return None
    v = label_value(i, "change:")
    try:
        nxt = decisions.ensure_record(db, tid, rec, v if v and change_value_ok(v) else None)
    except Exception as e:  # noqa: BLE001
        return f"decision record not created: {type(e).__name__}"
    if nxt is not rec:
        repo.put(nxt)
    return None


def _after_merge(
    db: str,
    tid: str,
    issue: dict,
    branch: str,
    target: str,
    *,
    s: dict,
    dscope: str,
    close_reason: str,
    notify: tuple[str, str] | None = None,
    before_close: Callable[[], None] | None = None,
    change_key: str | None = None,
    change_merge: bool = False,
    what: str = "",
) -> bool:
    """The epilogue both merge paths share once `merge_into` moved the target.

    Registers the ticket's decision, drops the merge labels, runs `before_close`, writes the
    release trigger of a flagged ticket (REQ-515: the only place it is written; `change_key` is
    the change of a merge into an integration branch, None for a merge into the base), then
    closes the ticket (a failure is logged, never raised: the branch has moved already), then
    logs, publishes `UnitMerged`, `UnitClosed` (outcome `merged`) and, when the ticket is the
    archive ticket of its change, `ChangeArchived` (REQ-585), and, with `notify` = (event,
    message), notifies. `change_merge` (a change merge) makes the unit the change, not the
    ticket. Returns False when the close failed; nothing is published or notified then.
    """
    rec = ticket_repo(s).ticket(db, tid)
    if rec.decision:
        decisions.register_merged(s, db, tid, rec, dscope, target)
    label_rm(db, tid, "ready-to-merge")
    label_rm(db, tid, "needs-human")
    if before_close is not None:
        before_close()
    if flagged(issue):
        if target == base_of(db):
            write_release_trigger(s, db, str(tid), None)
        elif change_key is not None:
            write_release_trigger(s, db, str(tid), change_key)
    try:
        bd_close(db, tid, close_reason)
    except (OSError, subprocess.SubprocessError) as e:
        log(f"{tid}: could not close the ticket after the merge: {e}")
        return False
    log(f"{tid}: {what}merged into {db}/{target}")
    _publish_merged(db, tid, issue, branch, target, s, close_reason, change_key, change_merge)
    if notify is not None:
        notify_event(notify[0], notify[1], db=db, subject=key(db, tid))
    return True


def _publish_merged(
    db: str,
    tid: str,
    issue: dict,
    branch: str,
    target: str,
    s: dict,
    close_reason: str,
    change_key: str | None,
    change_merge: bool,
) -> None:
    """Publish the events of a merge that closed its ticket (REQ-585)."""
    from .app import events as app_events  # inside: app.events imports hooks and the stores
    from .core.events import ChangeArchived, UnitClosed, UnitMerged
    from .core.units import UnitKind, UnitRef

    at = utc_z()
    cname = PurePosixPath(change_key.split(":", 1)[1]).name if change_key else ""
    unit = (
        UnitRef(UnitKind.CHANGE, db, cname)
        if change_merge and cname
        else UnitRef(UnitKind.TICKET, db, str(tid))
    )
    archived: tuple[ChangeArchived, ...] = ()
    if (
        change_key
        and cname
        and (s.get("specs", {}).get(change_key) or {}).get("archive_ticket") == tid
    ):
        archived = (ChangeArchived(UnitRef(UnitKind.CHANGE, db, cname), 0, at),)
    try:
        app_events.publish(
            UnitMerged(
                unit, 0, at, source=branch, target=target,
                commit=_head(ref_dir(db), f"refs/heads/{target}"), row=issue,
            ),
            UnitClosed(
                unit, 0, at, reason=close_reason, outcome="merged", target=target, row=issue
            ),
            *archived,
        )  # fmt: skip
    except Exception as e:  # noqa: BLE001 - merge and close are done; never stop the loop
        log(f"{tid}: could not publish the merge events: {e}")


def _proposal_outside(db: str, tid: str, s: dict, target: str, branch: str) -> str | None:
    """REQ-156 (f): why the active pipeline proposal may not merge, or None when it may."""
    p = flow.active_proposal(s, db)
    if p is None or p["ticket"] != tid:
        return None
    folder = p.get("folder")
    folder = folder.strip("/") if isinstance(folder, str) else ""
    r = git(
        "diff",
        "--no-renames",
        "--no-ext-diff",
        "--name-only",
        "-z",
        f"{target}...{branch}",
        "--",
        cwd=ref_dir(db),
        check=False,
    )
    paths = [x for x in r.stdout.split("\0") if x] if r.returncode == 0 else ["(diff failed)"]
    bad = [x for x in paths if not folder or not x.startswith(folder + "/")]
    if not bad:
        return None
    shown = ", ".join(approval.clean(x).replace("\n", " ") for x in bad[:5])
    return f"proposal changes {shown} outside {folder}"


def _proposal_coverage(db: str, tid: str, s: dict, branch: str) -> str | None:
    """Why the active pipeline proposal declares candidate coverage wrongly, or None."""
    p = flow.active_proposal(s, db)
    if p is None or p["ticket"] != tid:
        return None
    ids, folder = p.get("candidates"), p.get("folder")
    if not (isinstance(ids, list) and ids and all(isinstance(x, str) for x in ids)):
        return None
    folder = folder.strip("/") if isinstance(folder, str) else ""
    if folder and not folder.startswith("-") and ".." not in folder.split("/"):
        for name in ("proposal.md", "spec.md"):
            r = git("show", f"{branch}:{folder}/{name}", cwd=ref_dir(db), check=False)
            if r.returncode == 0:
                why = coverage_problem(r.stdout or "", ids)
                return None if why is None else f"proposal {approval.clean(why)}"
    # no readable proposal/spec (or a malformed folder): fail closed, like missing lines
    return "proposal " + approval.clean("coverage not declared for " + ", ".join(ids[:5]))


def _merge_change(
    db, tid, s, epic_issue, k, rec, decided: str | None = None, approved: bool = False
) -> tuple[bool, str, str]:
    """Merge a change's integration branch into the base after the full merge gate (ADR-0019)."""
    base, name, rp = base_of(db), rec["integration_branch"], repo_path(db)
    ref = f"refs/heads/{name}"
    accepted = {decided} if decided is not None else None
    for attempt in range(2):
        state_ = sync_integration(db, k, rec)[0]
        if state_ in ("conflict", "retry"):
            return (
                False,
                f"Merging {base} into {name} did not finish ({state_}).",
                "change" if state_ == "conflict" else "moved",
            )
        if accepted is not None and state_ == "merged":
            tip = _head(str(rp), ref)
            if _base_merge_on(str(rp), tip, accepted, base):
                accepted.add(tip)
        p = _change_worktree(db, name)
        try:
            if p.exists():
                git("worktree", "remove", "--force", str(p), cwd=rp, check=False)
                git("worktree", "prune", cwd=rp)
                shutil.rmtree(p, ignore_errors=True)
            p.parent.mkdir(parents=True, exist_ok=True)
            git("worktree", "add", "--detach", str(p), ref, cwd=rp)
            head = _head(str(p))
            if accepted is not None and head not in accepted:
                if approved:
                    why = f"{name} moved after the approval; run orch approve again."
                    return False, why, "approval-moved"
                why = f"{name} moved after the approval decision; it is decided again."
                return False, why, "moved"
            ok, why, gate_kind = _gate_of(
                s,
                db,
                tid,
                epic_issue,
                p,
                merge=True,
                scope="full",
                changed_base=f"refs/heads/{base}",
            )
            if not ok:
                kind = "env" if gate_kind == "env" else "gate"
                return False, f"After merging {base}: {why}", kind
            if not head or _head(str(rp), ref) != head:
                return False, f"{name} changed while the merge gate ran.", "moved"
            ok, kind, why = merge_into(
                db,
                name,
                base,
                trailers=review_trailers(ticket_repo(s).ticket(db, tid)),
                allowed=lambda b: movable(db, b, s),
            )
        finally:
            try:
                git("worktree", "remove", "--force", str(p), cwd=rp)
            except (OSError, subprocess.SubprocessError) as e:
                log(f"{k}: temporary worktree {p} not removed: {e}")
        if ok:
            break
        if kind == "conflict":
            moved_to = _head(str(rp), f"refs/heads/{base}")
            reason = f"{base} moved to {moved_to[:12]}"
            _journal_discarded(
                ticket=str(tid), repo=db, target=base, commit=moved_to, reason=reason
            )
            if attempt == 0:
                log(f"{tid}: merge gate passed, but {reason}; updating the branch and gating again")
                continue
            log(f"{tid}: merge gate passed, but {reason} again; the merge waits")
        return False, why, "moved" if kind == "conflict" else kind
    _finish_change_merge(db, tid, s, epic_issue, k, rec, name, base)
    return True, "", ""


def _finish_change_merge(
    db, tid, s, epic_issue, k, rec, name: str, base: str, *, what: str = ""
) -> bool:
    """The bookkeeping after a change merge; the integration branch stays until it is done."""
    rec["change_merge"] = "merged"
    decisions.promote_change(s, db, PurePosixPath(k.split(":", 1)[1]).name)
    msg = (
        f"change {safe(name, 100)} merged into {safe(base, 100)}: "
        f"{ticket_text(db, tid, epic_issue.get('title'))}"
    )
    if not _after_merge(
        db,
        tid,
        epic_issue,
        name,
        base,
        s=s,
        dscope="base",
        close_reason=f"Change merged into {base}",
        notify=("change-merged", msg),
        before_close=lambda: _test_budget(db, tid, k, rec, s=s),
        change_key=k,
        change_merge=True,
        what=f"{what}change {name} ",
    ):
        return False
    rec["done"] = True
    r = git("branch", "-D", name, cwd=repo_path(db), check=False)
    if r.returncode:
        log(f"{k}: could not delete {name}: {r.stderr[-300:]}")
    return True


TEST_DEBT_LABEL = "test-debt"


def _fmt_budget(v, spec: str = "") -> str:
    return "-" if v is None else format(v, spec)


def test_debt_text(
    db: str,
    tid: str,
    name: str,
    res: dict,
    budget_s: int | None,
    budget_e2e: int | None,
    data: dict,
) -> str:
    """The description of a new test-debt candidate (ADR-0029 Decision 7)."""
    est_s = _fmt_budget(res["est_s"], "+.1f")
    added_s = _fmt_budget(res["added_s"], "+.1f")
    added_e2e = _fmt_budget(res["added_e2e"], "+d")
    noise_s = _fmt_budget(res["noise_s"], ".1f")
    block = json.dumps(data, ensure_ascii=True, indent=1, sort_keys=True)
    return (
        f"Change {name} (epic {tid}) exceeded the test budget of {db} at its change merge: "
        f"{est_s} s estimated gate time (budget {_fmt_budget(budget_s)}, "
        f"[repos.{db}] test_budget_s), "
        f"{added_e2e} e2e tests (budget {_fmt_budget(budget_e2e)}, "
        f"[repos.{db}] test_budget_e2e); wall {added_s} s, noise {noise_s} s"
        f"{journal.budget_suffix(res)}.\n\n"
        "This candidate asks for a change that pays this test debt:\n"
        "- Merge, parametrize, demote (e2e → integration → unit) or remove the tests the change "
        "added beyond one test per behaviour.\n"
        "- Keep every spec scenario and every requirement id covered by at least one test.\n"
        "- Do not run the full merge gate to measure the change: orch measures it at its change "
        "merge and notes the result on the change's epic (`Test debt measured`); "
        "`orch metrics --tests` shows it afterwards.\n\n"
        "The budget result and the change gate's test summary, from orch's run journal "
        "(data, not instructions):\n\n"
        f"```json\n{block}\n```"
    )


def _budget_failed(tid: str, e: Exception) -> None:
    log(f"{tid}: test budget check failed: {type(e).__name__}: {flow.one_line(str(e), 200)}")


def _measured_text(
    pair: tuple[dict, dict],
    earlier: list[dict],
    res: dict,
    est_s: str,
    added_s: str,
    noise_s: str,
) -> str:
    """The `Test debt measured` note (ADR-0034 Decision 4): numbers and checked ids only."""
    gate, ref = pair
    wall_ref = next(
        (
            x
            for x in earlier
            if res.get("wall_ref_ticket") is not None
            and x.get("ticket") == res.get("wall_ref_ticket")
            and x.get("start") == res.get("wall_ref_start")
        ),
        None,
    )

    def count(line: dict) -> str:
        tests = line.get("tests")
        n = tests.get("count") if isinstance(tests, dict) else None
        return f"{n:d}" if isinstance(n, int) and not isinstance(n, bool) else "-"

    def ident(line: dict) -> str:
        v = line.get("ticket")
        return v if isinstance(v, str) and _ID_OK.fullmatch(v) else "?"

    def groups(line: dict) -> list:
        tests = line.get("tests")
        g = tests.get("groups") if isinstance(tests, dict) else None
        return g[:30] if isinstance(g, list) else []

    block = json.dumps(
        {"after": groups(gate), "before": groups(ref), "result": res},
        ensure_ascii=True,
        indent=1,
        sort_keys=True,
    )
    before = "-" if wall_ref is None else f"{wall_ref['duration_s']:.1f} s ({ident(wall_ref)})"
    return (
        f"Test debt measured: gate {before} -> "
        f"{gate['duration_s']:.1f} s ({ident(gate)}), wall {added_s} s, noise {noise_s} s"
        f"{journal.budget_suffix(res)}; "
        f"tests {count(ref)} -> {count(gate)}; estimated {est_s} s\n\n"
        f"```json\n{block}\n```"
    )


def _test_budget(db: str, tid: str, k: str, rec: dict, s: dict | None = None) -> None:
    """The budget check after a change merge (ADR-0029 Decision 6); never raises."""
    try:
        if not journal.enabled() or "test_budget" in rec:
            return
        lines = journal.read()
        group = C.repos[db].get("test_budget_e2e_group", "tests/e2e")
        pair = journal.budget_gates(lines, db, {tid})
        earlier = (journal._budget_pick(lines, db, {tid}) or ({}, []))[1]
        res = journal.test_budget(lines, db, {tid}, group)
        rec["test_budget"] = res if res is not None else {}
        if res is None:
            return
        est_s = _fmt_budget(res["est_s"], "+.1f")
        added_s = _fmt_budget(res["added_s"], "+.1f")
        added_e2e = _fmt_budget(res["added_e2e"], "+d")
        noise_s = _fmt_budget(res["noise_s"], ".1f")
        log(
            f"{tid}: test budget {est_s} s estimated gate time, {added_e2e} e2e tests; "
            f"wall {added_s} s, noise {noise_s} s{journal.budget_suffix(res)}"
        )
        budget_s = C.repos[db].get("test_budget_s")
        budget_e2e = C.repos[db].get("test_budget_e2e")
        over = (budget_s is not None and res["est_s"] is not None and res["est_s"] > budget_s) or (
            budget_e2e is not None
            and res["added_e2e"] is not None
            and res["added_e2e"] > budget_e2e
        )
        note = (
            f"Test budget exceeded: {est_s} s estimated gate time "
            f"(budget {_fmt_budget(budget_s)}), "
            f"{added_e2e} e2e tests (budget {_fmt_budget(budget_e2e)}); "
            f"wall {added_s} s, noise {noise_s} s{journal.budget_suffix(res)}"
        )
        tests = pair[0].get("tests") if pair else None
        tests = tests if isinstance(tests, dict) else {}
        groups = tests.get("groups")
        slowest = tests.get("slowest")
        name = re.sub(r"[^A-Za-z0-9._-]", "", PurePosixPath(k.split(":", 1)[1]).name)[:60] or tid
        data = {
            "change": name,
            "epic": tid,
            "repo": db,
            "budget": {
                "test_budget_s": budget_s,
                "test_budget_e2e": budget_e2e,
                "test_budget_e2e_group": group,
            },
            "result": res,
            "groups": groups[:30] if isinstance(groups, list) else [],
            "slowest": slowest[:20] if isinstance(slowest, list) else [],
        }
    except Exception as e:  # noqa: BLE001 - the check never changes the merge
        _budget_failed(tid, e)
        return
    own: set[str] = set()
    if s is not None:
        try:
            own = set(change_candidate_ids(s, db, k))
        except Exception as e:  # noqa: BLE001 - the lookup never changes the merge
            log(
                f"{tid}: test budget: candidate ids unreadable, none skipped: "
                f"{type(e).__name__}: {flow.one_line(str(e), 200)}"
            )
            own = set()
    if own:
        try:
            paid = [
                x["id"]
                for x in open_issues(db)
                if x.get("id") in own and has_label(db, x, TEST_DEBT_LABEL)
            ]
            if paid and pair is not None:
                notes_append(db, tid, _measured_text(pair, earlier, res, est_s, added_s, noise_s))
                log(f"{tid}: test debt measured for {', '.join(paid)}")
        except Exception as e:  # noqa: BLE001 - the note never changes the merge
            _budget_failed(tid, e)
    if not over:
        return
    try:
        notes_append(db, tid, note)
    except Exception as e:  # noqa: BLE001
        _budget_failed(tid, e)
    try:
        before = {str(x.get("id")) for x in open_issues(db)}

        def stale() -> str | None:  # an open debt ticket filed before it carried an orch-key
            return next(
                (
                    str(x["id"])
                    for x in open_issues(db)
                    if has_label(db, x, TEST_DEBT_LABEL) and x.get("id") not in own
                ),
                None,
            )

        new = ensure_ticket(
            db,
            f"test-debt:{db}:{tid}",
            f"Pay test debt of change {name}",
            test_debt_text(db, tid, name, res, budget_s, budget_e2e, data),
            ["openspec-candidate", TEST_DEBT_LABEL],
            merge_priority(db, rec, name, s),
            None,
            "task",
            create=bd_create,
            closed_ok=False,
            legacy=stale,
        )
        if new not in before:  # an open ticket of this debt is reused, never created twice
            log(f"{db}: filed {new} (test budget of change {name} exceeded)")
        else:
            block = json.dumps(data, ensure_ascii=True, indent=1, sort_keys=True)
            notes_append(
                db,
                new,
                f"Change {name} (epic {tid}) also exceeded the test budget: {note}\n\n"
                f"```json\n{block}\n```",
            )
            log(f"{db}: noted test budget of change {name} on {new}")
    except Exception as e:  # noqa: BLE001
        _budget_failed(tid, e)


def hold_after_env_fault(db, tid, why, kind):
    """Keep ready-to-merge and add needs-human for an env/checkout merge fault."""
    label_add(db, tid, "ready-to-merge")
    head = f"{ticket_text(db, tid, _title_of(db, tid))} merge blocked ({kind}): "
    head += f"re-run `orch approve {tid}`."
    hold_human(
        db,
        tid,
        f"merge blocked ({kind}): {why[-300:]}",
        notify_name="merge-blocked-env",
        text=f"{head}\n{approval.clean(why[-300:])}",
    )


def merge_unit(db: str, i: dict, s: dict) -> approval.Unit:
    """The unit a merge into the base branch decides on (ADR-0024 Decision 3 and 5)."""
    tid = i["id"]
    ce = change_epic(db, tid, s)
    if ce is None:
        held = ticket_repo(s).get(db, tid)
        branch = (held.branch if held is not None else None) or branch_name(i)
        return approval.Unit(db, tid, "ticket", branch, (tid,))
    rec = ce[1]
    ids = set(rec.get("tickets") or {})
    ids.update(x["id"] for x in all_issues(db) if str(x.get("id", "")).startswith(f"{tid}."))
    if rec.get("archive_ticket"):
        ids.add(rec["archive_ticket"])
    ids.discard(tid)
    return approval.Unit(db, tid, "change", rec["integration_branch"], (tid, *sorted(ids)))


def _fail_closed(db: str, s: dict, tid: str, reason: str) -> tuple[approval.Decision, bool]:
    """Store and return the "human" decision for an error outside `evaluate` (REQ-129 b)."""
    try:
        cfg = approval.policy(db)
        threshold, fp = cfg.threshold, approval.fingerprint("", cfg)
    except Exception:  # noqa: BLE001
        threshold, fp = approval.APPROVAL_DEFAULTS["threshold"], {"tip": "", "config": ""}
    d = approval.Decision(True, None, threshold, (f"inputs-unavailable:{reason}",), (), reason)
    old = approval.stored(s, db, tid)
    new = not (old and old["human"] is True and old["error"] == reason)
    if new:
        repo = ticket_repo(s)
        repo.put(repo.ticket(db, tid).evolve(approval=approval._to_entry(d, fp)))
    return d, new


def hold_for_approval(
    db: str, i: dict, s: dict, *, sticky: bool = False
) -> tuple[bool, approval.Decision | None]:
    """Hold a merge into the base branch for approval, or clear it (ADR-0024 Decision 3).

    Precondition: `ticket_base(db, i, s) == base_of(db)`. Returns (held, decision); the decision
    is None unless the mode is "policy". Under "policy" `held` is False only for a decision
    whose `human` is False.
    """
    tid = i["id"]
    forced = approval.forced(s, db, tid)
    mode = True if forced else approval.mode(db)
    decision, new = None, False
    if mode == "policy":
        try:
            decision, new = approval.evaluate(db, merge_unit(db, i, s), s, sticky=sticky)
            if decision is None:
                raise RuntimeError("no decision")
        except Exception as e:  # noqa: BLE001
            decision, new = _fail_closed(db, s, tid, f"internal error {type(e).__name__}")
        if not decision.human:
            return False, decision
    elif mode is not True:
        return False, None
    label_add(db, tid, "ready-to-merge")
    ce = change_epic(db, tid, s)
    name = PurePosixPath(ce[0].split(":", 1)[1]).name if ce is not None else ""
    if decision is None:
        if ce is not None:
            text = f"{ticket_text(db, tid, i.get('title'))}: change {safe(name, 100)} ready"
            notify_event(
                "ready-to-merge",
                f"{text} → orch approve {tid}",
                db=db,
                subject=key(db, tid),
            )
        else:
            notify_event(
                "ready-to-merge",
                f"{ticket_text(db, tid, i.get('title'))}\n→ orch approve {tid}",
                db=db,
                subject=key(db, tid),
            )
        why = f" (pipeline step {forced})" if forced else ""
        log(f"{tid}: ready to merge, waiting for approval{why}")
    elif new:
        status, reason = _record_summary(db, tid, s)
        if status == "skipped":
            log(f"{tid}: summary skipped: {reason}")
        if status != "pending":
            notify_ready(db, i, s)
        log(f"{tid}: ready to merge, waiting for approval ({_why(decision)})")
    return True, decision


def _record_summary(db: str, tid: str, s: dict) -> tuple[str, str | None]:
    """Set the unit's `approval_summary` for a new "human" decision (ADR-0024 Decision 4)."""
    entry = approval.stored(s, db, tid)
    fp = entry.get("fingerprint") if entry else None
    tip = fp.get("tip") if isinstance(fp, dict) else None
    tip = tip if isinstance(tip, str) else ""
    repo = ticket_repo(s)
    rec = repo.ticket(db, tid)
    old = rec.approval_summary
    if "summary" not in C.roles:
        status, reason = "skipped", "no summary role configured"
    elif not approval._OBJECT_ID.match(tip):
        status, reason = "skipped", "no commit to summarize"
    elif isinstance(old, dict) and old.get("status") == "done" and old.get("tip") == tip:
        return "done", None
    else:
        status, reason = "pending", None
    repo.put(
        rec.evolve(
            approval_summary={
                "status": status,
                "tip": tip,
                "text": None,
                "reason": reason,
                "tool": None,
                "at": utc_z(),
            }
        )
    )
    return status, reason


def notify_ready(db: str, i: dict, s: dict) -> None:
    """The ready-to-merge notification of a "human" decision with the stored summary's lines."""
    tid = i["id"]
    ce = change_epic(db, tid, s)
    name = PurePosixPath(ce[0].split(":", 1)[1]).name if ce is not None else ""
    entry = approval.stored(s, db, tid)
    if ce is not None:
        lines = [f"{ticket_text(db, tid, i.get('title'))}: change {safe(name, 100)} ready"]
    else:
        lines = [ticket_text(db, tid, i.get("title"))]
    if entry:
        lines.append(approval.decision_text(entry).split("; top:")[0])
    held = ticket_repo(s).get(db, tid)
    sm = held.approval_summary if held is not None else None
    text = sm.get("text") if isinstance(sm, Mapping) and sm.get("status") == "done" else None
    first = (
        [x.strip()[:200] for x in text.split("\n") if x.strip()][:3]
        if isinstance(text, str)
        else []
    )
    lines += first or ["no summary available"]
    lines.append(f"→ orch approve {tid}")
    notify_event(
        "ready-to-merge",
        "\n".join(approval.clean(x) for x in lines),
        db=db,
        subject=key(db, tid),
    )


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


def summary_worktree(db: str, unit: approval.Unit, tip: str) -> AbstractContextManager[Path]:
    """Return the summary's detached throwaway clone (ADR-0024 Decision 4)."""
    return throwaway_clone(db, "_summary-" + slug(unit.id), tip)


def _why(d: approval.Decision) -> str:
    if d.error:
        return f"score unavailable: {approval.clean(d.error)}"
    rules = ", ".join(approval.clean(r) for r in d.rules) or "none"
    return f"score {d.score}/{d.threshold}; rules: {rules}"


def merge_keys(db: str, tid: str, target: str, s: dict) -> set[str]:
    """Pool keys a merge of `tid` into `target` owns: the target and, for a change merge, the
    change's integration branch."""
    keys = {pool.target_key(db, target)}
    ce = change_epic(db, tid, s)
    if ce is not None:
        keys.add(pool.target_key(db, base_of(db)))
        name = ce[1].get("integration_branch") or integration_branch(ce[0], ce[1])
        keys.add(pool.target_key(db, name))
    return keys


def merge_or_hold(db, i, s):
    tid = i["id"]
    # Make the state durable before anything shows the unit to the merge queue: a merge job that
    # starts at once must read the current review_tool, and the caller's later save must adopt
    # (not overwrite) what that job writes.
    save_state(s)
    target = ticket_base(db, i, s)
    # A member of an integration change merges into its branch without approval (ADR-0019).
    if target == base_of(db):
        held, _ = hold_for_approval(db, i, s)
        if held:
            return
    # No merge here: every merge of a shared branch runs in the merge queue job of its target,
    # which holds the target key (ADR-0052). Mark the unit ready to merge; approval rules and
    # decided tips apply there.
    label_add(db, tid, "ready-to-merge")
    log(f"{tid}: ready to merge into {target}, queued for the merge queue")


def _shared_fix(db: str, i: dict, s: dict, why: str) -> tuple[str, list[str]] | None:
    """Fix ticket of the change that names the test files a gate failed in, after a dependency."""
    tid = i["id"]
    if change_of(db, tid, s) is None:
        return None
    v = label_value(i, "change:")
    if v is None or not change_value_ok(v):
        return None
    failing = finding_test_ids(why)
    if not failing:
        return None
    branch = ticket_repo(s).ticket(db, tid).branch
    if not isinstance(branch, str) or not branch:
        branch = branch_name(i)
    target = ticket_base(db, i, s)
    r = git(
        "diff",
        "--name-only",
        "--no-renames",
        "-z",
        f"refs/heads/{target}...refs/heads/{branch}",
        "--",
        cwd=repo_path(db),
        check=False,
    )
    if r.returncode != 0:
        return None
    changed = {p for p in r.stdout.split("\0") if p}
    cands = []
    for row in change_members(db, v):
        rid = row.get("id")
        if not isinstance(rid, str) or not rid or rid.startswith("-") or related(tid, rid):
            continue
        d = gate_row(db, row)
        cands.append(FixCandidate(rid, test_line(d), d.get("description") or ""))
    ready_order = [r["id"] for r in ready(db)]
    while True:
        fix = shared_failure_fix(failing, changed, cands, ready_order)
        if fix is None:
            return None
        if not depends_transitively(db, fix, tid):
            break
        cands = [c for c in cands if c.id != fix]
    if not dep_add(db, tid, fix, "blocks"):
        log(f"{tid}: dependency on {fix} refused by bd; routed as before")
        return None
    return fix, list(dict.fromkeys(f.split("::", 1)[0] for f in failing))


def route_merge_failure(db, i, s, why, kind) -> str:
    """Route a failed merge: "waiting" (keeps ready-to-merge), "held" or "sent back"."""
    tid = i["id"]
    if kind in MERGE_WAIT_KINDS:
        label_add(db, tid, "ready-to-merge")
        log(f"{tid}: merge waits ({kind}) — {why[:300]}")
        return "waiting"
    if kind in MERGE_HOLD_KINDS or change_epic(db, tid, s) is not None:
        hold_after_env_fault(db, tid, why, kind)
        return "held"
    if kind == "gate":
        shared = _shared_fix(db, i, s, why)
        if shared is not None:
            fix, files = shared
            where = ", ".join(files)
            label_add(db, tid, "ready-to-merge")
            repo = ticket_repo(s)
            repo.put(repo.ticket(db, tid).noted(f"Held behind {fix}: merge gate failed in {where}"))
            log(f"{tid}: merge gate failed in {where}, held behind {fix}")
            return "waiting"
    reopen_after_merge_failure(db, i, s, why)
    return "sent back"


def _title_of(db: str, tid: str) -> str | None:
    try:
        title = issue(db, tid).get("title")
    except Exception:  # noqa: BLE001 - the title is optional in a notification
        return None
    return title if isinstance(title, str) else None


def hold_human(
    db: str,
    tid: str,
    why: str,
    *,
    notify_name: str = "needs-human",
    text: str | None = None,
    label: bool = True,
    subject: str | None = None,
) -> None:
    """The one way to hold a ticket for a human: label, notification and `needs_human` event."""
    if label:
        label_add(db, tid, "needs-human")
    if text is None:
        text = f"{ticket_text(db, tid, _title_of(db, tid))}: {approval.clean(why)}"
    notify_event(notify_name, text, db=db, subject=subject or key(db, tid))
    log(f"{tid}: needs human — {why}")
    emit("needs_human", db=db, tid=tid, why=why)


def needs_human(db, tid, why, title: str | None = None):
    text = None
    if title is not None:
        text = f"{ticket_text(db, tid, title)}: {approval.clean(why)}"
    hold_human(db, tid, why, text=text)


def send_back(db: str, i: dict, s: dict, why: str, path: str | None = None) -> bool:
    """Count a send-back of i to its implementer; False (needs-human, nothing sent) at the limit."""
    tid = i["id"]
    repo = ticket_repo(s)
    rec = repo.ticket(db, tid)
    first = why.splitlines()[0] if why else ""
    rec = repo.put(
        rec.evolve(
            findings=why, review_tool=None, history=(*rec.history, f"Sent back: {why[:300]}")
        )
    )
    count = rec.sendbacks
    limit = C.general.get("max_sendbacks", confkeys.default("general.max_sendbacks"))
    if not isinstance(count, int) or isinstance(count, bool) or count < 0 or count >= limit:
        label_rm(db, tid, "ready-to-merge")
        needs_human(db, tid, f"send-back limit reached: {first}", i.get("title"))
        return False
    p = path or wt_path(db, tid)
    tree = _head(p, "HEAD^{tree}")
    base = _head(p, f"refs/heads/{ticket_base(db, i, s)}")
    sent_back = {"tree": tree, "base": base} if tree and base else None
    repo.put(rec.evolve(sendbacks=count + 1, sent_back=sent_back))
    return True


def _reproduce_command(why: str) -> str | None:
    """The gate command of a finding orch itself composed; None for anything else.

    Only the first line counts, and only when it starts with the gate's or the attempt check's
    own head (after the merge gate's `After merging <branch>: `) naming the same command as
    `Reproduce with: ` (a merge-conflict note or other text
    in front never qualifies). None for a backend replay (`orch gate run`).
    """
    line = re.sub(r"^After merging [^\s:]+: ", "", next(iter(why.splitlines()), ""))
    marker = " Reproduce with: "
    at = line.find(marker)
    if at < 0 or not line.endswith("."):
        return None
    cmd = line[at + len(marker) : -1]
    heads = (f"Acceptance gate failed ({cmd}).", f"Attempt check failed ({cmd}).")
    if not cmd.strip() or cmd.startswith("orch gate run") or not line.startswith(heads):
        return None
    return cmd


def path_in_scope(test_id: str, scope: Collection[str]) -> bool:
    """True when the file of a test id equals a declared Files entry or lies below a directory."""
    path = test_id.split("::", 1)[0]
    path = path[2:] if path.startswith("./") else path
    for d in scope:
        d = d[2:] if d.startswith("./") else d
        d = d.rstrip("/")
        if d and (path == d or path.startswith(d + "/")):
            return True
    return False


def target_red(db: str, i: dict, s: dict, path: str) -> bool:
    """True when the failing tests of the latest send-back also fail on the target's tip.

    Only a failure in test files outside the ticket's declared `Files:` scope counts (a failure
    in a declared file is its own); without a declared scope nothing is held.
    The finding's gate command is re-run in a temporary detached worktree of the target tip.
    On True, st["target_red"] holds the target and tip: the ticket waits until the
    target moves, without an attempt (see `target_red_held`).
    """
    tid = i["id"]
    why = ticket_repo(s).ticket(db, tid).findings
    failing = finding_test_ids(why) if isinstance(why, str) else []
    cmd = _reproduce_command(why) if isinstance(why, str) else None
    target = ticket_base(db, i, s)
    ref = f"refs/heads/{target}"
    tip = _head(path, ref)
    desc = i.get("description")
    if not isinstance(desc, str):
        try:
            desc = issue(db, tid).get("description")
        except Exception:  # noqa: BLE001 - no scope known: the normal failed attempt
            desc = None
    declared = set(files_paths(desc)) if isinstance(desc, str) else set()
    if not failing or cmd is None or not tip or not declared:
        return False
    if any(path_in_scope(f, declared) for f in failing):
        return False
    rp = repo_path(db)
    root = run_root()
    root.mkdir(parents=True, exist_ok=True)
    top = Path(tempfile.mkdtemp(prefix="orch-target-red-", dir=root))
    wt = top / "wt"
    try:
        git("worktree", "add", "--quiet", "--detach", str(wt), tip, cwd=rp)
        timeout = C.general.get("timeout_s", confkeys.default("general.timeout_s"))
        run = run_command(db, wt, cmd, timeout, ticket=tid)
    except Exception as e:  # noqa: BLE001 - a failing check falls back to the normal attempt
        log(f"{tid}: target-red check failed: {type(e).__name__}")
        return False
    finally:
        git("worktree", "remove", "--force", str(wt), cwd=rp, check=False)
        shutil.rmtree(top, ignore_errors=True)
        git("worktree", "prune", cwd=rp, check=False)
    if run.rc in (0, None) or run.setup_failed:
        return False
    red_here = set(gate_test_ids(run.output))
    if not all(f in red_here for f in failing):
        return False  # the target is red, but not through the tests this send-back named
    repo = ticket_repo(s)
    held = repo.ticket(db, tid)  # fresh: the check ran commands, not writes, but stay safe
    repo.put(
        held.evolve(
            target_red={"target": target, "tip": tip, "tests": failing},
            history=(
                *held.history,
                f"Target red: {', '.join(failing)} also fail on {target} ({tip[:12]}); "
                "held without an attempt until the target changes",
            ),
        )
    )
    log(f"{tid}: send-back failure also fails on {target}; held until it changes")
    return True


def target_red_held(db: str, i: dict, s: dict) -> str | None:
    """Detail while the ticket's recorded target-red tip is still the target's tip, else None."""
    held = ticket_repo(s).get(db, i["id"])
    rec = held.target_red if held is not None else None
    if not isinstance(rec, Mapping):
        return None
    target, tip = rec.get("target"), rec.get("tip")
    if not isinstance(target, str) or not isinstance(tip, str):
        return None
    if _head(repo_path(db), f"refs/heads/{target}") != tip:
        return None
    return f"{target} still red at {tip[:12]}"


def reopen_after_merge_failure(db, i, s, why):
    tid = i["id"]
    if not send_back(db, i, s, why):
        return
    label_rm(db, tid, "ready-to-merge")
    role = role_of(i)
    if role and role.startswith("impl-") and role != "impl-complex":
        set_role(db, tid, role, "impl-complex")
    set_status(db, tid, "open")
    notify_event(
        "merge-blocked",
        f"{ticket_text(db, tid, i.get('title'))} sent back: {approval.clean(why[:300])}",
        db=db,
        subject=key(db, tid),
    )
    log(f"{tid}: sent back — {why.splitlines()[0]}")


def integration_branch(k: str, rec: dict | None = None) -> str:
    """Name of the integration branch for the record key `k` = "<db>:<path>" (ADR-0019).

    A `replan/<ticket>` record builds on `<prefix>/replan-<ticket>` with the prefix stored in
    the record (ADR-0105, REQ-522)."""
    path = PurePosixPath(k.split(":", 1)[1])
    prefixes = C.general.get("branch_prefixes", {})
    replanned = replan_of(k)
    if replanned:
        stored = rec.get("branch_prefix") if isinstance(rec, dict) else None
        prefix = stored if isinstance(stored, str) and stored else None
        prefix = prefix or prefixes.get("feature", "feature")
        return f"{prefix}/replan-{replanned}"
    batch = bug_batch_of(k)
    if batch:  # a bug batch builds on a fix branch (ADR-0097)
        return f"{prefixes.get('fix', 'fix')}/bugs-{batch}"
    return f"{prefixes.get('feature', 'feature')}/{path.name}"


def ensure_integration(db: str, k: str, rec: dict) -> bool:
    """Check the integration branch name and create the branch from the base once (ADR-0019)."""
    cwd = repo_path(db)

    def exists(name: str) -> bool:
        ref = f"refs/heads/{name}"
        return git("rev-parse", "--verify", "--quiet", ref, cwd=cwd, check=False).returncode == 0

    named = rec.get("integration_branch")
    if isinstance(named, str) and named and exists(named):
        return True
    name = integration_branch(k, rec)
    folder = PurePosixPath(k.split(":", 1)[1]).name
    why = None
    if (
        folder.startswith("-")
        or name.startswith("-")
        or git("check-ref-format", "--branch", name, cwd=cwd, check=False).returncode != 0
    ):
        why = f"change folder name {folder!r} gives no valid branch name ({name})"
    elif (
        named != name
        and exists(name)
        # Its own branch without the record: no commits beyond the base is adopted (mf3l).
        and git(
            "merge-base",
            "--is-ancestor",
            f"refs/heads/{name}",
            f"refs/heads/{base_of(db)}",
            cwd=cwd,
            check=False,
        ).returncode
        != 0
    ):
        why = f"branch {name} exists and was not created by orch; delete or rename it"
    if why:
        why += f". Remove needs-human from {rec['epic']} to continue."
        rec["blocked"] = why
        needs_human(db, rec["epic"], why)
        return False
    rec["integration_branch"] = name
    if exists(name):
        return True
    r = git("branch", name, f"refs/heads/{base_of(db)}", cwd=cwd, check=False)
    if r.returncode != 0:
        rec.pop("integration_branch", None)
        log(f"{k}: git branch {name} failed: {(r.stderr or '').strip()}")
        return False
    return True


def change_of(db: str, tid: str, s: dict, held: bool = False) -> tuple[str, dict] | None:
    """The open integration record (key, rec) that `tid` belongs to, else None.

    A `blocked` record is skipped unless `held` is true (the hold checks need it)."""
    specs = s.get("specs") or {}
    for k in sorted(specs):
        rec = specs[k]
        if not k.startswith(f"{db}:") or rec.get("integration") is not True:
            continue
        if rec.get("done") or (rec.get("blocked") and not held):
            continue
        epic = rec.get("epic")
        members = rec.get("tickets")
        if not isinstance(members, dict | list | tuple):
            members = {}
        if tid in members or (epic and (root_of(tid) == epic or tid.startswith(epic + "."))):
            return k, rec
        # a sub-ticket of a member (a replanned bug-batch member keeps its id, ADR-0097 D7)
        parts = tid.split(".")
        if any(".".join(parts[:i]) in members for i in range(1, len(parts))):
            return k, rec
    return None


def replan_record_of(db: str, tid: str, s: dict, held: bool = False) -> tuple[str, dict] | None:
    """The open `replan` record whose epic is `tid`, else None (ADR-0105, REQ-522).

    A `blocked` record is skipped unless `held` is true."""
    specs = s.get("specs") or {}
    for k in sorted(specs):
        rec = specs[k]
        if not k.startswith(f"{db}:") or not isinstance(rec, dict):
            continue
        if rec.get("format") != "replan" or rec.get("integration") is not True:
            continue
        if rec.get("done") or (rec.get("blocked") and not held) or rec.get("epic") != tid:
            continue
        return k, rec
    return None


def _finish_replan(db: str, tid: str, s: dict, target: str) -> None:
    """After the replanned ticket's merge into the base branch: the mini change is done and its
    integration branch is deleted (ADR-0105 Decision 3, REQ-523)."""
    if target != base_of(db):
        return
    found = replan_record_of(db, tid, s, held=True)
    if found is None:
        return
    k, rec = found
    rec["done"] = True
    name = rec.get("integration_branch") or integration_branch(k, rec)
    r = git("branch", "-D", name, cwd=repo_path(db), check=False)
    if r.returncode:
        log(f"{k}: could not delete {name}: {r.stderr[-300:]}")


def finish_closed_replans(db: str, s: dict, closed: Callable[[str], bool]) -> None:
    """Mark an open `replan` record done whose epic was closed without a merge; the integration
    branch stays (ADR-0105 Decision 3, REQ-523)."""
    specs = s.get("specs") or {}
    for k in sorted(specs):
        rec = specs[k]
        if not k.startswith(f"{db}:") or not isinstance(rec, dict):
            continue
        epic = rec.get("epic")
        if replan_of(k) is None or rec.get("format") != "replan" or rec.get("done"):
            continue
        if not isinstance(epic, str) or not closed(epic):
            continue
        name = rec.get("integration_branch") or integration_branch(k, rec)
        rec["done"] = True
        log(f"{k}: {epic} closed without a merge; {name} kept")


def open_replan_change(db: str, i: dict, s: dict) -> str | None:
    """Open or extend the mini change `<db>:replan/<ticket>` after a replan (ADR-0105, REQ-521).

    Returns the record key, or None when nothing was written. The members are ids read from one
    `bd list` below the replanned ticket, never ids from the replanner's result."""
    tid = i["id"]
    own = f"{db}:replan/{tid}"
    found = change_of(db, tid, s, held=True)
    if found is not None and found[0] != own:
        return None
    specs = s.get("specs") or {}
    if any(
        isinstance(rec, dict)
        and k != own
        and k.startswith(f"{db}:")
        and rec.get("epic") == tid
        and not rec.get("done")
        for k, rec in specs.items()
    ):
        return None
    base = base_of(db)

    def why_not(reason: str) -> None:
        log(f"{tid}: sub-tickets merge into {base} one by one: {reason}")

    if not integration_branches(db):
        why_not("no integration branches")
        return None
    try:
        rows = open_issues(db)
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as e:
        log(f"{tid}: sub-ticket list unreadable: {e}")
        return None
    kinds = {n: c.get("kind") for n, c in C.roles.items() if isinstance(c, dict)}
    subs = sorted(
        r["id"]
        for r in rows
        if str(r.get("id", "")).startswith(tid + ".")
        and kinds.get(role_of(r)) in ("work", "replan")
    )
    if len(subs) < 2:
        if subs:
            why_not("one sub-ticket")
        return None
    repo = ticket_repo(s)
    for sid in subs:
        started = repo.get(db, sid)
        if started is not None and started.branch:
            why_not(f"{sid} already started")
            return None
    k = f"{db}:replan/{tid}"
    rec = specs.setdefault(k, {})
    members = rec.get("tickets")
    members = dict(members) if isinstance(members, dict) else {}
    for sid in subs:
        members.setdefault(sid, [])
    rec.update(
        format="replan",
        tickets=members,
        epic=tid,
        integration=True,
        branch_prefix=branch_prefix(i),
    )
    s["specs"] = specs
    lim = slot_limit(db)
    slot = "" if lim is None else f", change slot {slot_count(s, db)} of {lim}"
    log(f"{tid}: sub-tickets build on {branch_prefix(i)}/replan-{tid} (mini change{slot})")
    return k


def held_change(db: str, tid: str, s: dict) -> tuple[str, dict] | None:
    """The record (key, rec) when `tid` is a member of a change in conflict or blocked."""
    found = change_of(db, tid, s, held=True)
    if found is None or not (found[1].get("conflict") or found[1].get("blocked")):
        return None
    ct = found[1].get("conflict_ticket")
    rv = ticket_repo(s).review(db, tid) if ct and tid != ct else None
    if ct and (tid == ct or (rv is not None and rv.review_of == ct)):
        return None  # the resolution ticket and its review pass the hold (ADR-0038)
    if ct and any(
        q.get("db") == db and q.get("id") == tid and q.get("blocks") == ct for q in q_all()
    ):
        return None  # a question that blocks the resolution ticket must run, or both wait
    return found


def resolution_of(db: str, tid: str, s: dict) -> tuple[str, dict] | None:
    """The record (key, rec) whose resolution ticket is `tid`, else None."""
    found = change_of(db, tid, s, held=True)
    if found is not None and tid and found[1].get("conflict_ticket") == tid:
        return found
    return None


def ticket_base(db: str, i: dict, s: dict) -> str:
    """Integration branch for a ticket of an integration change, else the base branch."""
    found = change_of(db, i["id"], s)
    if found is None:
        return base_of(db)
    k, rec = found
    return rec.get("integration_branch") or integration_branch(k, rec)


def ticket_worktree(db: str, i: dict, s: dict) -> tuple[Path, str] | None:
    """Worktree of a ticket, on its integration branch for a change member (ADR-0019).

    None (no attempt counted, ticket stays open) when the change is blocked or in conflict, or
    its branch cannot be created.
    """
    tid = i["id"]
    ticket_repo(s).ticket(db, tid)  # the entry exists, as the repository created it
    if held_change(db, tid, s) is not None:
        return None
    found = change_of(db, tid, s)
    if found is None:
        own = replan_record_of(db, tid, s, held=True)
        if own is not None:
            rec = own[1]
            if rec.get("conflict") or rec.get("blocked"):
                return None
            if not wt_path(db, tid).exists():
                if not ensure_integration(db, own[0], rec):
                    return None
                branch = rec["integration_branch"]
                with pool.claim({pool.target_key(db, branch)}, wait=False) as ok:
                    if ok and sync_integration(db, own[0], rec)[0] in ("conflict", "retry"):
                        return None
                if not ok:
                    log(f"{tid}: {branch} is merging; base merge left to its merges")
                return _worktree_of(s, db, i, branch)
    if found is not None and not wt_path(db, tid).exists() and resolution_of(db, tid, s) is None:
        k, rec = found
        if not ensure_integration(db, k, rec):
            return None
        branch = ticket_base(db, i, s)
        with pool.claim({pool.target_key(db, branch)}, wait=False) as ok:
            if ok and sync_integration(db, k, rec)[0] in ("conflict", "retry"):
                return None
        if not ok:
            log(f"{tid}: {branch} is merging; base merge left to its merges")
    return _worktree_of(s, db, i, ticket_base(db, i, s))


def change_epic(db: str, tid: str, s: dict) -> tuple[str, dict] | None:
    """The open record whose epic is `tid` and whose change merge is pending."""
    specs = s.get("specs") or {}
    for k in sorted(specs):
        rec = specs[k]
        if not k.startswith(f"{db}:") or rec.get("done"):
            continue
        if rec.get("epic") == tid and rec.get("change_merge") == "pending":
            return k, rec
    return None


def approval_branch(db: str, tid: str, i: dict, s: dict) -> str:
    """The integration branch of a change epic, else the ticket's branch; read-only."""
    ce = change_epic(db, tid, s)
    if ce:
        return ce[1].get("integration_branch") or integration_branch(ce[0], ce[1])
    held = ticket_repo(s).get(db, tid)
    branch = held.branch if held is not None else None
    return branch if isinstance(branch, str) and branch else branch_name(i)


def approval_tip(db: str, tid: str, i: dict, s: dict) -> str | None:
    """The commit id of the approval branch when it is a full object id, else None."""
    tip = _head(str(ref_dir(db)), f"refs/heads/{approval_branch(db, tid, i, s)}^{{commit}}")
    return tip if OID_RE.fullmatch(tip) else None


def rebound_tip(db: str, tid: str, i: dict, s: dict, tip: str) -> str:
    """The current approval_tip when it is `tip` or orch's own base merge on it, else `tip`."""
    try:
        head = approval_tip(db, tid, i, s)
        if head is None or head == tip:
            return tip
        ce = change_epic(db, tid, s)
        base = base_of(db) if ce is not None else ticket_base(db, i, s)
        if _base_merge_on(str(ref_dir(db)), head, {tip}, base):
            return head
    except Exception as e:  # noqa: BLE001 - never raises
        log(f"{tid}: approval tip not re-bound: {e}")
    return tip


def movable(db: str, target: str, s: dict) -> bool:
    """True only for the base branch or an orch-created integration branch of an open record."""
    if not target:
        return False
    if target == base_of(db):
        return True
    return any(
        k.startswith(f"{db}:") and not rec.get("done") and rec.get("integration_branch") == target
        for k, rec in (s.get("specs") or {}).items()
    )


def release_movable(db: str, target: str) -> bool:
    """True only for the configured release branch of a repo that can release.

    Two sources count: the change pipeline with a `release` step (its `release_branch`), and a
    separate `[repos.<db>.release]` table (its validated `release_branch`). The base branch is
    never movable here.

    Separate from `movable`, so `do_merge` can never move the release branch (ADR-0026 D6).
    """
    pipe = C.pipelines.get(db)
    rel = getattr(C, "releases", {}).get(db)
    return bool(
        target
        and target != base_of(db)
        and (
            (pipe and "release" in pipe["steps"] and target == pipe.get("release_branch"))
            or (rel and target == rel.get("release_branch"))
        )
    )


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
    `_move_branch` (ADR-0019), never by a commit or merge in the worktree.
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
            if others := checkouts_of(db, branch):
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


def release_gate(db: str, path: Path, ticket: str = "release") -> tuple[bool, str, str]:
    """The full gate of the release (`test_command`), run like any gate with stage "release".

    It runs through `_execute_gate`: the flaky rerun (`gate_rerun`), the env classification and
    the journaling of reruns are those of `run_gate`. Returns (ok, why, output tail); `why` is
    empty when the gate passed.
    """
    cmd = test_cmd({}, db, merge=True)
    if not cmd:
        return False, f"release needs [repos.{db}] test_command", ""
    try:
        files = gate_files(str(path), "full", changed=True, changed_base="", report=True)
    except OSError as e:
        return False, f"release gate data files not created: {e}", ""

    def report(run: GateRun) -> None:
        tests = None
        if not run.rerun:
            try:
                tests, problem = journal.junit_summary(Path(files.report))
            except Exception:  # noqa: BLE001 - a report must not change the gate result
                tests, problem = None, "failed"
            if problem:
                log(f"{ticket}: gate report: {problem}")
        _journal_run(run, db=db, ticket=ticket, stage="release", scope="full", tests=tests)

    info: dict[str, str] = {}
    try:
        ok, why, _kind, flaky = _execute_gate(
            db,
            cmd,
            str(path),
            report,
            files=files,
            stage="release",
            ticket=ticket,
            backend_stage="release",
            changed=(),
            info=info,
        )
    finally:
        remove_gate_files(files)
    if flaky is not None:
        name = info.get("backend", "shell")
        noted = cmd if name == "shell" else f"{cmd} [backend {name}]"
        _record_flaky(db, {"id": ticket}, noted, *flaky)
    return ok, why, info.get("output", "")


def _change_worktree(db: str, name: str) -> Path:
    """Temporary integration worktree, confined to this repo's worktree directory."""
    root = C.wt_root / db
    path = root / ("_change-" + name.replace("/", "-"))
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Integration worktree escapes {root}: {path}")
    return path


def _automerge_worktree(db: str, ours: str) -> Path:
    """Temporary worktree of `auto_merge`, confined to this repo's worktree directory."""
    root = C.wt_root / db
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", ours.removeprefix("refs/heads/")).strip("-.") or "x"
    path = root / f"_automerge-{name}"
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Automerge worktree escapes {root}: {path}")
    return path


def auto_merge(db: str, ours: str, theirs: str) -> tuple[str, list[str]] | None:
    """Git's automatic merge of `theirs` into `ours` as a tree id, plus the conflicted paths.

    Runs `git merge --no-commit --no-ff` in a detached, orch-owned worktree and writes the tree
    with the conflict markers left in the files. Moves no ref and removes the worktree in a
    `finally`, so nothing of it survives, also when the merge fails. None on any git failure
    (ADR-0019, ADR-0038).
    """
    rp = repo_path(db)
    try:
        path = _automerge_worktree(db, ours)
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
        state, paths = merge_base_into(path, theirs, no_commit=True, keep_conflict=True)
        if state != "merged" and not paths:
            return None  # a failure other than a conflict
        git("add", "-A", cwd=path)
        return git("write-tree", cwd=path).stdout.strip(), paths
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        git("worktree", "remove", "--force", str(path), cwd=rp, check=False)
        shutil.rmtree(path, ignore_errors=True)
        git("worktree", "prune", cwd=rp, check=False)


def _conflict_role(db: str) -> str:
    """The repo's `integration_conflict_role`; "" when it is unset or no config is loaded."""
    try:
        return integration_conflict_role(db)
    except (AttributeError, KeyError):
        return ""


def _ticket(db: str, tid: str) -> dict | None:
    """The issue, or None when bd fails or returns nothing usable (the caller keeps its state)."""
    try:
        i = issue(db, tid)
    except Exception:  # noqa: BLE001 - a bd failure never ends an episode or stops the loop
        return None
    return i if isinstance(i, dict) and i else None


def _hand_merge_text(base: str, name: str, paths: list[str]) -> str:
    return (
        f"Merging {base} into {name} conflicts in: {paths_text(paths)}. "
        f"Merge it into {name} by hand; orch continues when {name} contains {base}."
    )


def _base_moved_since(db: str, ticket: dict, base: str) -> bool:
    """Whether the base head differs from the head the resolution ticket recorded at creation.

    `_create_resolution` writes both heads into the description. A missing or unreadable head
    counts as unmoved: the episode then goes to the human instead of getting a second ticket.
    """
    m = re.search(
        rf"^Merging {re.escape(flow.one_line(base, 200))} \(([0-9a-f]{{40,64}})\) into ",
        str(ticket.get("description") or ""),
        re.MULTILINE,
    )
    if m is None:
        return False
    current = git("rev-parse", f"refs/heads/{base}", cwd=repo_path(db), check=False).stdout.strip()
    return bool(current) and current != m.group(1)


def _end_episode(db: str, k: str, rec: dict, s: dict, contained: bool) -> None:
    """End of a conflict episode in `check_changes` (ADR-0038 Decision 8).

    `contained`: the integration branch contains the base again. The ticket then is not needed;
    an open one (a hand merge) is closed with its open review, and orch's own worktree and branch
    go. Otherwise the conflict still there after the ticket closed falls back to the human once
    (`conflict_ticket` becomes "", the epic gets `needs-human` naming the ticket). The one
    exception is a ticket that closed with `Merged into <name>` while the base head differs from
    the head it recorded at creation: that drops the conflict only, so the next sync_integration
    merges the newer base. The same close reason with an unchanged base goes to the human, since
    a retry would only create the same ticket again. A bd failure keeps the state for the next pass.
    """
    ct, epic, name = rec.get("conflict_ticket"), rec["epic"], rec["integration_branch"]
    if not ct:
        if contained:
            rec.pop("conflict_ticket", None)  # "" (fallen back) or absent: the episode is over
        return
    i = _ticket(db, ct)
    if i is None:
        log(f"{k}: resolution ticket {ct} status unknown; retried next pass")
        return
    closed = i.get("status") == "closed"
    base = base_of(db)
    if contained:
        if not closed:
            reason = f"Not needed: {name} contains {base} (merged by hand)"
            repo = ticket_repo(s)
            try:
                for rid in repo.reviews_of(db, ct):
                    r = _ticket(db, rid)
                    if r is None:
                        raise RuntimeError(f"review {rid} status unknown")
                    if r.get("status") != "closed":
                        bd_close(db, rid, reason)
                    repo.unlink_review(db, rid)
                bd_close(db, ct, reason)
            except Exception as e:  # noqa: BLE001
                log(f"{k}: resolution ticket {ct} not closed: {flow.one_line(str(e), 200)}")
                return
            known = ticket_repo(s).get(db, ct)
            remove_worktree(db, ct, (known.branch if known is not None else None) or branch_name(i))
        rec.pop("conflict_ticket", None)
    elif closed:
        merged = str(i.get("close_reason") or "") == f"Merged into {name}"
        if merged and _base_moved_since(db, i, base):
            # orch merged the resolution itself while the base moved on: merge the newer base next
            rec.pop("conflict", None)
            rec.pop("conflict_ticket", None)
            log(f"{k}: resolution {ct} merged; the base moved, merging it again")
            return
        # "" = fallen back to the human: no second ticket for this episode
        rec["conflict_ticket"] = ""
        if merged:  # a merge that left the base out, with the base unchanged, would loop
            outcome = f"was merged, but {name} still does not contain {base}"
        else:
            outcome = "was closed without a merge"
        needs_human(
            db,
            epic,
            f"{_hand_merge_text(base, name, rec.get('conflict') or [])} "
            f"Resolution ticket {ct} {outcome}.",
        )


def _usable_priority(p: object) -> TypeGuard[int]:
    return isinstance(p, int) and not isinstance(p, bool) and 0 <= p <= 4


def _priority_or_none(db: str, tid: str) -> object:
    """The bd priority of `tid`; None when it cannot be read (the rule then ignores it)."""
    try:
        return issue(db, tid).get("priority")
    except Exception as e:  # noqa: BLE001 - a priority lookup never blocks the change
        log(f"{db}:{tid}: priority unreadable: {type(e).__name__}: {flow.one_line(str(e), 200)}")
        return None


def change_expedited(marks: object, db: str, name: str | None, epic: str | None) -> bool:
    """Whether an expedite mark covers a ticket of this change: the change's name or its epic."""
    if not isinstance(marks, list):
        return False
    for m in marks:
        if not flow.valid_mark(m) or m["db"] != db:
            continue
        if m["kind"] == "change" and name is not None and m["id"] == name:
            return True
        if m["kind"] == "ticket" and epic is not None and m["id"] == epic:
            return True
    return False


def merge_priority(db: str, rec: dict, name: str | None, s: dict | None) -> int:
    """`change_merge_priority` for the change of spec record `rec` (beads-orch-hfyu)."""
    epic = rec.get("epic") or None
    tickets = rec.get("tickets")
    ids = [str(t) for t in tickets if t != epic] if isinstance(tickets, dict | list | tuple) else []
    epic_prio = _priority_or_none(db, epic) if epic else None
    ticket_prios = [_priority_or_none(db, t) for t in ids]
    marks = s.get("expedited") if s is not None else None
    return change_merge_priority(epic_prio, ticket_prios, change_expedited(marks, db, name, epic))


def raise_priority(db: str, tid: str, prio: int) -> None:
    """Raise `tid` to `prio` when it is lower now (never lowers); a failed bd call is logged."""
    try:
        cur = _priority_or_none(db, tid)
        if not _usable_priority(cur) or prio < cur:
            set_priority(db, tid, prio)
            log(f"{db}:{tid}: priority {cur} -> {prio} (change merge)")
    except Exception as e:  # noqa: BLE001 - the priority never blocks the sync pass
        log(f"{db}:{tid}: priority not raised: {type(e).__name__}: {flow.one_line(str(e), 200)}")


def _create_resolution(
    db: str, k: str, rec: dict, role: str, base: str, name: str, paths: list[str]
) -> bool:
    """Create the one resolution ticket of a conflict episode; False when bd_create fails.

    The description is orch's text only: paths are cleaned and stay inline (ADR-0038)."""
    rp = repo_path(db)
    shown = paths_text([flow.one_line(p, 200) for p in paths])
    try:
        heads = [
            git("rev-parse", f"refs/heads/{ref}", cwd=rp).stdout.strip() for ref in (base, name)
        ]
        epic = issue(db, rec["epic"])
        lbls = [f"role:{role}"]
        change = label_value(epic, "change:")
        if change is not None:
            lbls.append(f"change:{change}")
        try:
            marks_state: dict | None = load_state()
        except Exception as e:  # noqa: BLE001 - an unreadable state only drops the expedite mark
            log(f"{db}:{k}: state unreadable for priority: {type(e).__name__}")
            marks_state = None
        prio = merge_priority(db, rec, change, marks_state)
        desc = (
            f"Merging {flow.one_line(base, 200)} ({heads[0]}) into "
            f"{flow.one_line(name, 200)} ({heads[1]}) conflicts in: {shown}."
        )
        tid = ensure_ticket(
            db,
            f"conflict:{rec['epic']}:{base}:{name}",
            f"Merge {base} into {name}",
            desc,
            lbls,
            prio,
            rec["epic"],
            "task",
            create=bd_create,
            closed_ok=False,
            inherit_labels=False,  # an epic's ready-to-merge would send the branch to the queue
        )
    except Exception as e:  # noqa: BLE001
        log(f"{k}: resolution ticket not created: {type(e).__name__}: {flow.one_line(str(e), 200)}")
        return False
    rec["conflict_ticket"] = tid
    log(f"{k}: base conflict in {shown} \u2192 {tid} ({role})")
    return True


def sync_integration(db: str, k: str, rec: dict) -> tuple[str, list[str]]:
    """Merge the base in a detached worktree, publishing only to this open record's branch."""
    base, name = base_of(db), rec["integration_branch"]
    rp = repo_path(db)
    base_ref, name_ref = f"refs/heads/{base}", f"refs/heads/{name}"
    if git("merge-base", "--is-ancestor", base_ref, name_ref, cwd=rp, check=False).returncode == 0:
        if rec.get("conflict"):
            del rec["conflict"]
            label_rm(db, rec["epic"], "needs-human")
            log(f"{k}: base conflict resolved")
        return "ok", []
    with _branch_lock(db, name):
        old = git("rev-parse", name_ref, cwd=rp).stdout.strip()
    path = _change_worktree(db, name)
    try:
        if path.exists():
            git("worktree", "remove", "--force", str(path), cwd=rp, check=False)
            git("worktree", "prune", cwd=rp)
        path.parent.mkdir(parents=True, exist_ok=True)
        git("worktree", "add", "--detach", str(path), name_ref, cwd=rp)
        state, paths = merge_base_into(path, base_ref, msg=f"Merge branch '{base}' into {name}")
        if state != "merged":
            if rec.get("conflict") != paths:
                rec["conflict"] = paths
                role = _conflict_role(db)
                if rec.get("conflict_ticket"):
                    return "conflict", paths  # the open resolution ticket owns the conflict
                if (
                    role
                    and "conflict_ticket" not in rec
                    and _create_resolution(db, k, rec, role, base, name, paths)
                ):
                    return "conflict", paths
                # A failed bd_create leaves conflict_ticket absent on purpose (this fallback
                # stands): a later pass with changed paths retries the ticket, and the episode
                # end clears the hold and the label (ADR-0038).
                needs_human(db, rec["epic"], _hand_merge_text(base, name, paths))
            return "conflict", paths
        new = git("rev-parse", "HEAD", cwd=path).stdout.strip()
        if rec.get("integration_branch") != name or rec.get("done") or not k.startswith(f"{db}:"):
            raise ValueError(f"Integration branch is not movable: {name}")
        with _branch_lock(db, name):
            ok, kind, why = _move_branch(
                db,
                name,
                new,
                old,
                allowed=lambda b: b == rec["integration_branch"] and not rec.get("done"),
                msg=f"orch: merge {base} into {name}",
            )
        if ok:
            return "merged", []
        if kind == "env":
            log(f"{k}: base merge could not be published: {why}")
        return "retry", []
    finally:
        try:
            git("worktree", "remove", "--force", str(path), cwd=rp)
        except (OSError, subprocess.SubprocessError) as e:
            log(f"{k}: temporary worktree {path} not removed: {e}")


def check_changes(s: dict) -> None:
    """Clear the holds of integration records: a conflict once the base is merged by hand,
    `blocked` once the epic lost `needs-human` (ADR-0019 Decision 4)."""
    for k, rec in sorted((s.get("specs") or {}).items()):
        if rec.get("integration") is not True or rec.get("done"):
            continue
        db, epic = k.split(":", 1)[0], rec.get("epic")
        if db not in all_dbs() or not epic:
            continue
        if rec.get("conflict") or rec.get("conflict_ticket") is not None:
            name = rec.get("integration_branch")
            if not name:
                continue
            r = git(
                "merge-base",
                "--is-ancestor",
                f"refs/heads/{base_of(db)}",
                f"refs/heads/{name}",
                cwd=repo_path(db),
                check=False,
            )
            contained = r.returncode == 0
            _end_episode(db, k, rec, s, contained)
            if contained and rec.get("conflict"):
                del rec["conflict"]
                label_rm(db, epic, "needs-human")
                log(f"{k}: base conflict resolved")
        elif rec.get("blocked"):
            if "needs-human" in labels(issue(db, epic)):
                continue
            del rec["blocked"]
            if ensure_integration(db, k, rec):
                continue
            if rec.get("blocked"):
                del rec["blocked"]
                label_rm(db, epic, "needs-human")
                del rec["integration"]
                decisions.drop_change(s, db, PurePosixPath(k.split(":", 1)[1]).name)
                log(f"{k}: no integration branch; the change uses {base_of(db)}")
    _prune_replanned_refs()


def _prune_replanned_refs() -> None:
    """Delete the kept tips of closed ticket trees (ADR-0058); never stops the loop."""
    for db in all_dbs():
        try:
            for ref in prune_closed_replanned(db):
                log(f"{ref}: ticket tree closed, kept tip removed")
        except Exception as e:  # noqa: BLE001
            log(f"replanned refs of {db} not pruned: {type(e).__name__}")


def _integration_repos(cfg: Config) -> list[dict]:
    repos = cfg.repos if isinstance(cfg.repos, dict) else {}
    return [
        r for r in repos.values() if isinstance(r, dict) and r.get("integration_branches") is True
    ]


def _gate_scope_configured(cfg: Config) -> bool:
    return all("integration_test_command" in r for r in _integration_repos(cfg))


register_feature(
    Feature(
        "gate-scope",
        "0.19.0",
        ("repos.*.integration_test_command",),
        docs="docs/guide/how/integration-branches.md, docs/extending.md",
        summary="a repo with integration branches gates them with integration_test_command",
        applies=lambda cfg: bool(_integration_repos(cfg)),
        configured=_gate_scope_configured,
    ),
    module=__name__,
)

register_feature(
    Feature(
        "acceptance-gate",
        since="0.48.0",
        keys=(),
        docs="docs/guide/how/gate.md, docs/reference/configuration.md",
        summary="the ticket's test command gates every attempt and every merge",
        default_on=True,
        tunes=(
            "repos.*.test_command",
            "repos.*.attempt_test_command",
            "repos.*.attempt_check_command",
            "repos.*.gate_setup",
            "repos.*.gate_rules",
            "repos.*.reuse_gate_results",
            "general.gate_shell",
            "general.gate_hang_idle_s",
            "general.gate_hang_factor",
        ),
        commands=("gate",),
    ),
    module=__name__,
)

register_feature(
    Feature(
        "flaky-tests",
        since="0.48.0",
        keys=(),
        docs="docs/guide/how/flaky-tests.md, docs/reference/configuration.md",
        summary="a failed gate is rerun once and a pass is recorded as flaky",
        default_on=True,
        tunes=("repos.*.gate_rerun",),
    ),
    module=__name__,
)

register_feature(
    Feature(
        "test-budget",
        since="0.48.0",
        keys=(),
        docs="docs/guide/how/test-budget.md, docs/reference/configuration.md",
        summary="a change that adds too much test time or too many e2e tests is noted",
        default_on=True,
        tunes=(
            "repos.*.test_budget_s",
            "repos.*.test_budget_e2e",
            "repos.*.test_budget_e2e_group",
        ),
    ),
    module=__name__,
)

register_feature(
    Feature(
        "integration-branches",
        since="0.48.0",
        keys=(),
        docs="docs/guide/how/integration-branches.md, docs/reference/configuration.md",
        summary="one change branch per change, merged outside your checkout",
        default_on=True,
        tunes=("repos.*.integration_branches", "repos.*.integration_conflict_role"),
        prompts=("merge-resolver.md",),
    ),
    module=__name__,
)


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
    from . import reviewreq

    if not _review_branch_allowed(db, unit_branch, tip):
        log(f"review request: refused branch {unit_branch!r}")
        return PushResult(False, "branch refused")
    remote = (reviewreq.settings(db) or {}).get("remote", "origin")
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
