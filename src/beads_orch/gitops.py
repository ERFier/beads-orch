"""Git: one worktree per ticket, the read-only snapshot, commits, gate and merge."""

from __future__ import annotations

import os
import re
import stat
import subprocess
import tempfile
from pathlib import Path

from .beads import (
    bd_close,
    issue,
    label_add,
    label_rm,
    label_value,
    open_descendants,
    open_issues,
    role_of,
    set_role,
    set_status,
)
from .config import C, all_dbs, base_of, repo_path
from .failures import classify_gate
from .hooks import emit
from .notify import notify
from .state import tstate
from .util import git, log, sh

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


def branch_name(i):
    prefix = label_value(i, "branch:") or C.general.get("branch_prefixes", {}).get(
        i.get("issue_type") or i.get("type") or "task", "feature"
    )
    return f"{prefix}/{i['id']}-{slug(i.get('title', ''))}"


def wt_path(db, tid):
    return C.wt_root / db / tid


def worktree(db, i, st):
    tid, rp = i["id"], repo_path(db)
    st["branch"] = st.get("branch") or branch_name(i)
    path, branch = wt_path(db, tid), st["branch"]
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        git("worktree", "prune", cwd=rp, check=False)  # folder deleted by hand
        if git("rev-parse", "--verify", "--quiet", branch, cwd=rp, check=False).returncode == 0:
            git("worktree", "add", str(path), branch, cwd=rp)
        else:
            git("worktree", "add", "-b", branch, str(path), base_of(db), cwd=rp)
    return path, branch


def is_clean(path):
    return not git("status", "--porcelain", cwd=path).stdout.strip()


def sync_with_base(db, path):
    """Merge the base branch into a clean feature branch."""
    if not is_clean(path):
        return True
    if git("merge", "--no-edit", base_of(db), cwd=path, check=False).returncode:
        git("merge", "--abort", cwd=path, check=False)
        return False
    return True


def remove_worktree(db, tid, branch):
    rp = repo_path(db)
    git("worktree", "remove", "--force", str(wt_path(db, tid)), cwd=rp, check=False)
    if branch:
        git("branch", "-D", branch, cwd=rp, check=False)


def refresh_snapshot(dbs):
    C.snap.mkdir(parents=True, exist_ok=True)
    for db in dbs:
        path, rp = C.snap / db, repo_path(db)
        if not path.exists():
            git("worktree", "prune", cwd=rp, check=False)
            git("worktree", "add", "--detach", str(path), base_of(db), cwd=rp)
        else:
            git("checkout", "-f", "--detach", base_of(db), cwd=path)
            git("clean", "-fd", cwd=path)
    return [C.snap / d for d in dbs]


def reference_dirs(rc, db):
    ref = rc.get("reference", "system")
    if ref == "all":
        return refresh_snapshot(all_dbs())
    if ref == "system" and db != C.system:
        return refresh_snapshot([C.system])
    return []


# ------------------------------------------------------------------ commits


def commit_subject(db, path, i, st, reason=None):
    """First commit on a branch: the ticket title. Later commits say why they exist."""
    ahead = git("rev-list", "--count", f"{base_of(db)}..HEAD", cwd=path, check=False).stdout.strip()
    if ahead in ("", "0"):
        return i.get("title", i["id"])
    if reason:
        return reason
    if st.get("findings"):
        return f"Address review findings for {i['id']}"
    return f"Continue work on {i['id']}"


def commit_body(tid, res, tool):
    parts = [res.get("summary") or ""]
    if res.get("origin"):
        parts.append(f"Origin: {res['origin']}")
    parts.append(f"Ticket: {tid}")
    trailer = C.tools.get(tool, {}).get("coauthor")
    if trailer:
        parts.append(f"Co-Authored-By: {trailer}")
    return "\n\n".join(p for p in parts if p)


def commit_all(path, subject, body):
    git("add", "-A", cwd=path)
    if git("diff", "--cached", "--quiet", cwd=path, check=False).returncode:
        git("commit", "-m", subject[:72], "-m", body, cwd=path)


# ------------------------------------------------------------------ gate and merge


def test_cmd(i, db, merge=False):
    """Merge: test_command, else TEST: line.

    Attempt: TEST: line, attempt_test_command, test_command.
    """
    if merge and C.repos[db].get("test_command"):
        return C.repos[db]["test_command"]
    for line in (i.get("description") or "").splitlines():
        if line.strip().upper().startswith("TEST:"):
            return line.split(":", 1)[1].strip().strip("`")
    attempt = C.repos[db].get("attempt_test_command")
    if not merge and isinstance(attempt, str) and attempt:
        return attempt
    return C.repos[db].get("test_command", "")


def gate_script(setup: str, command: str) -> str:
    """The script for the gate shell (ADR-0011 Decision 1); `command` if setup is empty."""
    if not setup:
        return command
    fail = '} || { s=$?; printf setup > "$ORCH_GATE_STATUS"; exit "$s"; }'
    return f"{{ {setup}\n{fail}\n{command}"


def _remove_status(status: str) -> None:
    """Remove the gate status file; a failed removal is logged, never raised."""
    try:
        Path(status).unlink(missing_ok=True)
    except OSError as e:
        log(f"gate status file not removed: {e}")


def _setup_failed(status: str) -> bool:
    """True when the status file holds exactly `setup`; any problem means False."""
    try:
        fd = os.open(status, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return False
            return os.read(fd, 64).decode("utf-8", errors="replace").strip() == "setup"
        finally:
            os.close(fd)
    except OSError:
        return False


def run_gate(db, i, path, merge=False):
    """Run the acceptance gate. Returns (ok, why, gate_kind).

    gate_kind is "env" for environment/infra failures or "code" for test failures.
    Callers use gate_kind to route env failures to needs_human without counting an attempt.
    A failing `gate_setup` is reported through a temp ORCH_GATE_STATUS file and is "env".
    """
    cmd = test_cmd(i, db, merge=merge)
    if not cmd:
        return True, "", "code"
    setup = C.repos[db].get("gate_setup", "")
    timeout = C.general.get("timeout_s", 3600)
    status = ""
    try:
        if setup:
            fd, status = tempfile.mkstemp(prefix="orch-gate-status-")
            os.close(fd)
            r = sh(
                [*C.gate_shell, gate_script(setup, cmd)],
                cwd=path,
                check=False,
                timeout=timeout,
                group=True,
                extra_env={"ORCH_GATE_STATUS": status},
            )
        else:
            r = sh([*C.gate_shell, cmd], cwd=path, check=False, timeout=timeout, group=True)
        if r.returncode:
            setup_failed = bool(setup) and _setup_failed(status)
        else:
            return True, "", "code"
    except subprocess.TimeoutExpired:
        return False, f"Acceptance gate timed out ({cmd})", "code"
    finally:
        if status:
            _remove_status(status)
    output = r.stdout + r.stderr
    gate_kind = classify_gate(
        r.returncode, output, shell=C.gate_shell[0], setup_failed=setup_failed
    )
    if setup_failed:
        return False, f"gate setup failed (exit {r.returncode})\n{output[-2500:]}", gate_kind
    return False, f"Acceptance gate failed ({cmd}):\n{output[-2500:]}", gate_kind


MERGE_HOLD_KINDS = frozenset({"env", "checkout", "children"})


def do_merge(db, tid, s):
    """Bring the branch up to date, re-run the gate, merge --no-ff into the base branch.

    Returns (ok, why, kind) with kind in
    {conflict, gate, env, checkout, children, merge, ""}. Open sub-tickets are checked first.
    """
    kids = open_descendants(tid, open_issues(db))
    if kids:
        return False, f"Open sub-tickets: {', '.join(kids)}. Close them before merging.", "children"
    i, st = issue(db, tid), tstate(s, db, tid)
    path, branch = worktree(db, i, st)
    base = base_of(db)
    if not sync_with_base(db, path):
        why = f"Merging {base} into {branch} conflicts. Merge it and resolve the conflicts."
        return False, why, "conflict"
    ok, why, gate_kind = run_gate(db, i, path, merge=True)
    if not ok:
        kind = "env" if gate_kind == "env" else "gate"
        return False, f"After merging {base}: {why}", kind
    rp = repo_path(db)
    head = git("rev-parse", "--abbrev-ref", "HEAD", cwd=rp).stdout.strip()
    if head != base:
        return False, f"The main checkout of {db} is on {head}, not {base}.", "checkout"
    if git("status", "--porcelain", "--untracked-files=no", cwd=rp).stdout.strip():
        return False, f"The main checkout of {db} has uncommitted changes.", "checkout"
    r = git("merge", "--no-ff", "--no-edit", branch, cwd=rp, check=False)
    if r.returncode:
        git("merge", "--abort", cwd=rp, check=False)
        return False, f"Merge of {branch} into {base} failed: {r.stderr[-500:]}", "merge"
    label_rm(db, tid, "ready-to-merge")
    label_rm(db, tid, "needs-human")
    bd_close(db, tid, f"Merged into {base}")
    remove_worktree(db, tid, branch)
    log(f"{tid}: merged into {db}/{base}")
    emit("merged", db=db, ticket=i, branch=branch)
    return True, "", ""


def hold_after_env_fault(db, tid, why, kind):
    """Keep ready-to-merge and add needs-human for an env/checkout merge fault."""
    label_add(db, tid, "ready-to-merge")
    label_add(db, tid, "needs-human")
    head = f"{tid} ({db}) merge blocked ({kind}): re-run `orch approve {tid}`."
    notify(f"{head}\n{why[-300:]}", "Merge blocked (env)")
    log(f"{tid}: merge blocked ({kind}), held for human — {why[-300:]}")


def merge_or_hold(db, i, s):
    tid = i["id"]
    if C.repos[db].get("require_approval", True):
        label_add(db, tid, "ready-to-merge")
        notify(f"{tid} ({db}): {i.get('title', '')}\n→ orch approve {tid}", "Ready to merge")
        log(f"{tid}: ready to merge, waiting for approval")
        return
    ok, why, kind = do_merge(db, tid, s)
    if not ok:
        if kind in MERGE_HOLD_KINDS:
            hold_after_env_fault(db, tid, why, kind)
        else:
            reopen_after_merge_failure(db, i, s, why)


def reopen_after_merge_failure(db, i, s, why):
    tid, st = i["id"], tstate(s, db, i["id"])
    label_rm(db, tid, "ready-to-merge")
    role = role_of(i)
    if role and role.startswith("impl-") and role != "impl-complex":
        set_role(db, tid, role, "impl-complex")
    st["findings"] = why
    set_status(db, tid, "open")
    notify(f"{tid} ({db}) sent back: {why[:300]}", "Merge blocked")
    log(f"{tid}: sent back — {why.splitlines()[0]}")
