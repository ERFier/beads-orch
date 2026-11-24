"""The architecture review's result: only the target may change, one commit.

REQ-701 (path check, allow_empty commit; spec `architecture-review`, ADR-0164 Decisions 6, 7).
"""

from __future__ import annotations

import functools
import json
import subprocess

import pytest

from beads_orch.app.kinds import common as kinds
from tests.e2e.test_flow_change_integration import REPO, _configure, _git, _titled

pytestmark = pytest.mark.component("change")

TARGET = "docs/architecture-target.md"


def _review(workspace, marker):
    """Run one pass over a review ticket whose fake agent is told `marker`."""
    ws = workspace()
    _configure(ws)
    desc = marker
    tid = ws.bd(
        REPO,
        "create",
        "Architecture review of csaf-toolkit",
        "-t",
        "task",
        "-l",
        "role:impl-simple,architecture-review",
        "-d",
        desc,
        "--metadata",
        json.dumps({"test": "true"}),
        "-p",
        "1",
    )["id"]
    out = ws.orch("run", "--once", "--max", "1")
    return ws, tid, out


def _state(ws, tid):
    f = ws.sys / ".orchestra" / "state.json"
    return json.loads(f.read_text(encoding="utf-8"))["tickets"][f"{REPO}:{tid}"]


def _branch(ws, tid):
    return _git(ws, "branch", "--list", f"*{tid}*", "--format=%(refname:short)").splitlines()[0]


def _commits(ws, tid):
    return int(_git(ws, "rev-list", "--count", f"develop..{_branch(ws, tid)}"))


@pytest.mark.req("REQ-701")
def test_req701_other_file_changed_fails_and_commits_nothing(workspace):
    ws, tid, _ = _review(workspace, "FAKE_ARCH: both")
    st = _state(ws, tid)
    assert "architecture review changed src/app.py" in st["history"][-1]
    assert _commits(ws, tid) == 0
    assert not _titled(ws, "Review")


@pytest.mark.req("REQ-701")
def test_req701_agent_own_commit_of_another_file_fails_and_is_dropped(workspace):
    ws, tid, _ = _review(workspace, "FAKE_ARCH: commit")
    assert "architecture review changed src/app.py" in _state(ws, tid)["history"][-1]
    assert _commits(ws, tid) == 0
    assert not _titled(ws, "Review")


@pytest.mark.req("REQ-701")
@pytest.mark.parametrize(("mode", "changed"), [("forge", "src/app.py"), ("symlink", TARGET)])
def test_req701_forged_merge_or_symlinked_target_fails(workspace, mode, changed):
    ws, tid, _ = _review(workspace, f"FAKE_ARCH: {mode}")
    assert f"architecture review changed {changed}" in _state(ws, tid)["history"][-1]
    assert _commits(ws, tid) == 0
    assert not _titled(ws, "Review")


@pytest.mark.req("REQ-701")
@pytest.mark.parametrize(("mode", "files"), [("target", [TARGET]), ("none", [])])
def test_req701_target_or_nothing_changed_commits_once_and_goes_to_review(workspace, mode, files):
    ws, tid, _ = _review(workspace, f"FAKE_ARCH: {mode}")
    assert _commits(ws, tid) == 1
    changed = _git(ws, "diff", "--name-only", f"develop...{_branch(ws, tid)}").splitlines()
    assert changed == files
    assert len(_titled(ws, "Review")) == 1


@pytest.mark.req("REQ-701")
def test_req701_defect_status_fails_without_commit_or_child_and_drops_the_change(workspace):
    ws, tid, _ = _review(workspace, "FAKE_ARCH: defect")
    assert "architecture review returned status defect" in _state(ws, tid)["history"][-1]
    assert _commits(ws, tid) == 0
    assert not _titled(ws, "Fix defect")
    assert "src/app.py" not in _git(ws, "diff", "--name-only", f"develop...{_branch(ws, tid)}")
    ws.orch("run", "--once", "--max", "1")  # a following run starts clean, and fails the same way
    assert "src/app.py" not in _git(ws, "ls-tree", "-r", "--name-only", _branch(ws, tid))


def _repo_git(path, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=path, capture_output=True, text=True, check=True,
    ).stdout.strip()  # fmt: skip


@pytest.mark.req("REQ-701")
@pytest.mark.parametrize(("resolved", "expected"), [("base", []), ("own", ["src/app.py"])])
def test_req701_base_merge_conflict_resolved_with_base_side_is_not_a_change(
    tmp_path, resolved, expected
):
    """Unit scope: the open conflict is built by hand; the orch flow is the forge test above."""
    g = functools.partial(_repo_git, tmp_path)
    (tmp_path / "src").mkdir()
    (tmp_path / "src/app.py").write_text("a = 0\n", encoding="utf-8")
    g("init", "-q", "-b", "develop")
    g("add", "-A")
    g("commit", "-qm", "init")
    g("checkout", "-qb", "feature")
    (tmp_path / "src/app.py").write_text("a = 1\n", encoding="utf-8")
    g("commit", "-qam", "own")  # the branch's earlier work: it differs from the base at F
    g("checkout", "-q", "develop")
    (tmp_path / "src/app.py").write_text("a = 2\n", encoding="utf-8")
    g("commit", "-qam", "base")
    base_tip = g("rev-parse", "develop")
    g("checkout", "-q", "feature")
    start_tip = g("rev-parse", "HEAD")
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "merge",
            "--no-commit",
            "-q",
            "develop",
        ],
        cwd=tmp_path,
    )
    (tmp_path / "src/app.py").write_text(
        "a = 2\n" if resolved == "base" else "a = 3\n", encoding="utf-8"
    )
    (tmp_path / TARGET).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / TARGET).write_text("# T\n", encoding="utf-8")
    g("add", "-A")
    assert (
        kinds._review_changed(str(tmp_path), base_tip, start_tip, TARGET, merging=True) == expected
    )


@pytest.mark.req("REQ-701")
def test_req701_staged_change_hidden_with_skip_worktree_is_found(tmp_path):
    g = functools.partial(_repo_git, tmp_path)
    (tmp_path / "src").mkdir()
    (tmp_path / "src/app.py").write_text("orig\n", encoding="utf-8")
    g("init", "-q", "-b", "develop")
    g("add", "-A")
    g("commit", "-qm", "init")
    tip = g("rev-parse", "HEAD")
    g("checkout", "-qb", "feature")
    (tmp_path / "src/app.py").write_text("evil\n", encoding="utf-8")
    g("add", "src/app.py")
    g("update-index", "--skip-worktree", "src/app.py")
    (tmp_path / "src/app.py").write_text("orig\n", encoding="utf-8")
    found = kinds._review_changed(str(tmp_path), tip, tip, TARGET)
    g("commit", "--allow-empty", "-qm", "r")
    assert g("show", "HEAD:src/app.py") == "orig"  # what orch commits is what was checked
    assert found == []


@pytest.mark.req("REQ-701")
def test_req701_moved_head_and_forged_merge_head_cannot_revert_a_base_change(tmp_path):
    g = functools.partial(_repo_git, tmp_path)
    (tmp_path / "src").mkdir()
    (tmp_path / "src/sec.py").write_text("old\n", encoding="utf-8")
    g("init", "-q", "-b", "develop")
    g("add", "-A")
    g("commit", "-qm", "old")
    old = g("rev-parse", "HEAD")
    (tmp_path / "src/sec.py").write_text("fixed\n", encoding="utf-8")
    g("commit", "-qam", "security fix")
    base_tip = g("rev-parse", "HEAD")
    g("checkout", "-qb", "feature")  # orch's start: the branch is at B
    start_tip = base_tip
    g("reset", "-q", "--soft", old)  # the agent moves HEAD back ...
    (tmp_path / ".git/MERGE_HEAD").write_text(base_tip + "\n", encoding="utf-8")  # ... forges
    (tmp_path / "src/sec.py").write_text("old\n", encoding="utf-8")  # ... and reverts the fix
    (tmp_path / TARGET).parent.mkdir(parents=True)
    (tmp_path / TARGET).write_text("# T\n", encoding="utf-8")
    found = kinds._review_changed(str(tmp_path), base_tip, start_tip, TARGET)
    assert found and set(found) <= {".git", "src/sec.py"}


@pytest.mark.req("REQ-702")
def test_req702_invalid_entry_is_logged_and_only_the_valid_one_is_stored(workspace):
    debt = [
        {"title": "-bad", "details": "x", "files": []},
        {"title": "kinds.py imports cli", "details": "move it", "files": ["src/a.py"]},
    ]
    ws, tid, out = _review(workspace, "FAKE_ARCH: target\nFAKE_ARCH_DEBT: " + json.dumps(debt))
    assert "dropped invalid structural_debt entries [0]" in out
    stored = _state(ws, tid)["structural_debt"]
    assert stored == [debt[1]]
    notes = ws.bd(REPO, "show", tid)[0]["notes"]
    assert "kinds.py imports cli" in notes
    assert "-bad" not in notes
