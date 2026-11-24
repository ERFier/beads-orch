"""REQ-106 (k): a work run whose pending merge names a commit off the base is never committed.

After a `done` work run, `process_work` fails the attempt with `base merge not resolved:
MERGE_HEAD is not on <merge_base>` unless `MERGE_HEAD` is an ancestor of `refs/heads/<base>`
(R-213). An agent-resolved base merge that orch started still commits as before.
"""

from __future__ import annotations

import os
import shutil

import pytest

from tests.e2e.test_flow import _state_ticket
from tests.e2e.test_req_base_sync import _conflicting, _git, _head, _hook, _ticket

pytestmark = pytest.mark.component("git")

DB = "csaf-toolkit"
DONE = 'open(\'.orch-result.json\', \'w\').write(\'{"status": "done", "summary": "x"}\')\n'
GIT_PATH = (
    "import subprocess\n"
    "mh = subprocess.run(['git', 'rev-parse', '--git-path', 'MERGE_HEAD'],"
    "capture_output=True, text=True).stdout.strip()\n"
)


def _set_merge_head(text: str) -> str:
    """Hook body: write `text` (one sha per line) as the worktree's MERGE_HEAD, then report done."""
    return GIT_PATH + f"open(mh, 'w').write({text!r})\n" + DONE + "EXIT = 0\n"


def _commit_a_file() -> str:
    """Hook body: commit one file on the ticket's branch, then report done."""
    return (
        "import subprocess\n"
        "open('b.txt', 'w').write('b\\n')\n"
        "subprocess.run(['git', 'add', '-A'], check=True)\n"
        "subprocess.run(['git', 'commit', '-qm', 'B'], check=True)\n" + DONE + "EXIT = 0\n"
    )


def _develop_moves_on_while_merging() -> str:
    """Hook body: while a base merge is in progress, move develop on, then report done.

    Outside a merge the hook does nothing (the first run of the ticket)."""
    return (
        "import os, subprocess\n"
        + GIT_PATH
        + "if os.path.exists(mh):\n"
        + "    def git(*a):\n"
        + "        return subprocess.run(['git', *a], capture_output=True, text=True).stdout.strip()\n"
        + "    tip = git('rev-parse', 'refs/heads/develop')\n"
        + "    tree = git('rev-parse', 'refs/heads/develop^{tree}')\n"
        + "    new = git('commit-tree', tree, '-p', tip, '-m', 'develop moves on')\n"
        + "    git('update-ref', 'refs/heads/develop', new)\n"
        + "    "
        + DONE.replace("\n", "\n    ").rstrip()
        + "\n"
        + "    EXIT = 0\n"
    )


def _develop_tip(ws) -> str:
    return _git(ws, "rev-parse", "develop").stdout.strip()


def _commit_off(ws, parent: str, msg: str) -> str:
    tree = _git(ws, "rev-parse", f"{parent}^{{tree}}").stdout.strip()
    return _git(ws, "commit-tree", tree, "-p", parent, "-m", msg).stdout.strip()


def _run_with_merge_head(ws, tmp_path, text: str) -> tuple[str, dict]:
    """One ticket whose agent writes `text` as MERGE_HEAD; develop must not move."""
    before = _develop_tip(ws)
    tid = _ticket(ws, f"FAKE_HOOK: {_hook(tmp_path, _set_merge_head(text))}")
    ws.orch("run", "--max", "1")
    assert _develop_tip(ws) == before
    return tid, _state_ticket(ws, DB, tid)


def test_req106_merge_head_forged_fails_the_attempt(workspace, tmp_path):
    ws = workspace()
    (tmp_path / "b").mkdir()
    hook_b = _hook(tmp_path / "b", _commit_a_file())
    b = _ticket(ws, f"FAKE_HOOK: {hook_b}", title="Ticket B")
    ws.orch("run", "--max", "1")
    b_tip = _head(ws, b)
    assert b_tip != _develop_tip(ws)

    tid, st = _run_with_merge_head(ws, tmp_path, b_tip + "\n")

    assert any("base merge not resolved: MERGE_HEAD is not on develop" in h for h in st["history"])
    assert _head(ws, tid) == _develop_tip(ws)


def test_req106_merge_head_ancestor_of_a_forged_tip_fails_the_attempt(workspace, tmp_path):
    ws = workspace()
    mid = _commit_off(ws, _develop_tip(ws), "not on develop")
    _commit_off(ws, mid, "forged tip")  # mid is an ancestor of this tip, not of develop

    tid, st = _run_with_merge_head(ws, tmp_path, mid + "\n")

    assert any("base merge not resolved: MERGE_HEAD is not on develop" in h for h in st["history"])
    assert _head(ws, tid) == _develop_tip(ws)


def test_req106_merge_head_multi_line_fails_the_attempt(workspace, tmp_path):
    ws = workspace()
    (tmp_path / "b").mkdir()
    b = _ticket(ws, f"FAKE_HOOK: {_hook(tmp_path / 'b', _commit_a_file())}", title="Ticket B")
    ws.orch("run", "--max", "1")
    b_tip = _head(ws, b)

    # rev-parse reads only the first line (on develop); git commit would take B's tip as a parent
    tid, st = _run_with_merge_head(ws, tmp_path, f"{_develop_tip(ws)}\n{b_tip}\n")

    assert any("base merge not resolved: MERGE_HEAD is not on develop" in h for h in st["history"])
    assert _head(ws, tid) == _develop_tip(ws)


def test_req106_merge_head_own_base_merge_is_committed(workspace, tmp_path):
    ws = workspace()
    tid = _ticket(
        ws,
        f"FAKE_RESOLVE: ours\nFAKE_HOOK: {_hook(tmp_path, _develop_moves_on_while_merging())}",
    )
    _conflicting(ws, tid)
    older = _develop_tip(ws)  # the develop tip orch merges in; it moves on during the run

    ws.orch("run", "--max", "1")

    head = _head(ws, tid)
    parents = _git(ws, "rev-list", "--parents", "-n1", head).stdout.split()
    assert len(parents) == 3, _state_ticket(ws, DB, tid)["history"]
    assert _git(ws, "merge-base", "--is-ancestor", older, head, check=False).returncode == 0
    assert _git(ws, "merge-base", "--is-ancestor", older, "develop", check=False).returncode == 0


def test_req106_merge_head_check_error_fails_the_attempt(workspace, tmp_path, monkeypatch):
    ws = workspace()
    real = shutil.which("git")
    assert real
    # a git on PATH that fails only the MERGE_HEAD ancestor check (return code 128)
    shim = tmp_path / "shim"
    shim.mkdir()
    (shim / "git").write_text(
        "#!/usr/bin/env python3\n"
        "import os, sys\n"
        "a = sys.argv[1:]\n"
        "if a[:3] == ['merge-base', '--is-ancestor', 'MERGE_HEAD']:\n"
        "    sys.exit(128)\n"
        f"os.execv({real!r}, [{real!r}, *a])\n"
    )
    (shim / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{shim}{os.pathsep}{os.environ['PATH']}")

    tid, st = _run_with_merge_head(ws, tmp_path, _develop_tip(ws) + "\n")

    assert any("base merge not resolved: MERGE_HEAD is not on develop" in h for h in st["history"])
    assert _head(ws, tid) == _develop_tip(ws)
