"""The `openspec-archive` kind: archive a finished OpenSpec change with the CLI, deterministically.

No agent is involved. The CLI merges the change's delta specs into openspec/specs/ and moves the
folder to openspec/changes/archive/. The result goes through a branch, the validation gate and,
if configured, `orch approve`, like any other change.
"""

from __future__ import annotations

import shlex
import subprocess

from . import confkeys, openspec
from .beads import claimed, set_status
from .config import C
from .gitops import commit_all, merge_or_hold, repo_path, ticket_worktree, wt_path
from .hooks import kind
from .kinds import needs_human
from .specs import spec_ref
from .state import tstate
from .util import git, log, sh

DEFAULT_ARCHIVE = "openspec archive {name} --yes"
DEFAULT_VALIDATE = "openspec validate --all"
LOCK = "openspec/changes/archive/.openspec-archive.lock"


def _run(cmd, cwd):
    try:
        r = sh(
            cmd,
            cwd=cwd,
            check=False,
            timeout=C.general.get("timeout_s", confkeys.default("general.timeout_s")),
            group=True,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        return False, repr(e)
    output = r.stdout + r.stderr
    # OpenSpec validation prints errors before potentially thousands of warning lines. Keep
    # those warnings from pushing the actionable failure out of the diagnostic tail.
    lines = [line for line in output.splitlines() if "⚠ [WARNING]" not in line]
    return r.returncode == 0, "\n".join(lines)[-2000:]


def _drop_sent_back(db, tid, s) -> bool:
    """Forget the branch and worktree of a sent-back archive ticket; False if that failed.

    The archive is deterministic, so the retry archives again from the base branch tip, which
    also picks up a fix made there since the merge gate failed. The marker stays until the
    worktree and the branch are verifiably gone, so a failed cleanup is retried on the next pass.
    """
    st = tstate(s, db, tid)
    if not st.get("sent_back"):
        return True
    rp, path, branch = repo_path(db), wt_path(db, tid), st.get("branch")
    diag = []

    def run(*args):
        r = git(*args, cwd=rp, check=False)
        if r.returncode != 0:
            diag.append((r.stderr or "").strip())

    if path.exists():
        run("worktree", "remove", "--force", str(path))
    run("worktree", "prune")
    if isinstance(branch, str) and branch:
        run("branch", "-D", branch)
    left = []
    if path.exists():
        left.append(f"worktree {path}")
    if isinstance(branch, str) and branch:
        ref = git("rev-parse", "-q", "--verify", f"refs/heads/{branch}", cwd=rp, check=False)
        if ref.returncode == 0:
            left.append(f"branch {branch}")
    if left:
        what = " and ".join(left)
        log(f"{tid}: sent back, but could not remove {what}; retrying next pass: {' '.join(diag)}")
        return False
    st.pop("sent_back", None)
    log(f"{tid}: sent back, archiving again from the base branch")
    return True


@kind("openspec-archive")
def process_archive(db, i, role, rc, s):
    tid = i["id"]
    ref = spec_ref(i, db)
    if not ref or ref.repo != db:
        return needs_human(db, tid, "archive ticket without a Spec: line for this repo")
    try:
        name = openspec.change_name(ref.path)
    except ValueError as e:
        return needs_human(db, tid, str(e))
    if not _drop_sent_back(db, tid, s):
        return
    got = ticket_worktree(db, i, s)
    if got is None:
        return
    if not claimed(db, tid):
        return
    path, branch = got
    folder = path / ref.path
    if not (folder / openspec.MARKER).exists():
        set_status(db, tid, "open")
        return needs_human(db, tid, f"{ref.path} is not on {branch}; was it archived already?")
    caps = openspec.capabilities(folder)
    cfg = C.repos[db]

    archive_cmd = [
        a.replace("{name}", name) for a in shlex.split(cfg.get("openspec_archive", DEFAULT_ARCHIVE))
    ]
    ok, out = _run(archive_cmd, path)
    if ok and caps:
        # Guard against archiving without merging the delta specs (a reported OpenSpec bug).
        touched = git("status", "--porcelain", "--", "openspec/specs", cwd=path).stdout.strip()
        if not touched:
            ok, out = (
                False,
                f"archive wrote nothing to openspec/specs although the change has "
                f"delta specs for {', '.join(caps)}.\n{out}",
            )
    if ok and (path / LOCK).exists():
        # The CLI left its lock behind; committing it would block every later archive.
        ok, out = False, f"the archive left {LOCK} behind; refusing to commit it.\n{out}"
    if ok:
        ok, out = _run(shlex.split(cfg.get("openspec_validate", DEFAULT_VALIDATE)), path)
    if not ok:
        git("reset", "--hard", cwd=path, check=False)
        git("clean", "-fd", cwd=path, check=False)
        set_status(db, tid, "open")
        return needs_human(db, tid, f"archiving {name} failed:\n{out}")

    body = (
        f"Merge the delta specs of the OpenSpec change {name} into the living specs "
        f"({', '.join(caps) or 'no capabilities'}) and move the change to the archive.\n\n"
        f"Ticket: {tid}"
    )
    commit_all(path, f"Archive OpenSpec change {name}", body)
    log(f"{tid}: archived {name}")
    merge_or_hold(db, i, s)
