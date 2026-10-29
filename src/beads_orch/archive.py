"""The `openspec-archive` kind: archive a finished OpenSpec change with the CLI, deterministically.

No agent is involved. The CLI merges the change's delta specs into openspec/specs/ and moves the
folder to openspec/changes/archive/. The result goes through a branch, the validation gate and,
if configured, `orch approve`, like any other change.
"""

from __future__ import annotations

import shlex
import subprocess

from . import openspec
from .beads import set_status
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
        r = sh(cmd, cwd=cwd, check=False, timeout=C.general.get("timeout_s", 3600), group=True)
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        return False, repr(e)
    return r.returncode == 0, (r.stdout + r.stderr)[-2000:]


def _drop_sent_back(db, tid, s):
    """Forget the branch and worktree of a sent-back archive ticket.

    The archive is deterministic, so the retry archives again from the base branch tip, which
    also picks up a fix made there since the merge gate failed.
    """
    st = tstate(s, db, tid)
    if not st.pop("sent_back", None):
        return
    rp, path, branch = repo_path(db), wt_path(db, tid), st.get("branch")
    if path.exists():
        git("worktree", "remove", "--force", str(path), cwd=rp, check=False)
    git("worktree", "prune", cwd=rp, check=False)
    if isinstance(branch, str) and branch:
        git("branch", "-D", branch, cwd=rp, check=False)
    log(f"{tid}: sent back, archiving again from the base branch")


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
    _drop_sent_back(db, tid, s)
    got = ticket_worktree(db, i, s)
    if got is None:
        return
    set_status(db, tid, "in_progress")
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
