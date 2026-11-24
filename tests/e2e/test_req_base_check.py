"""ADR-0018 Decision 4, REQ-98/REQ-99: the base is checked before a review run and the merge gate."""

from __future__ import annotations

import json
import subprocess

import pytest

from tests.e2e.test_flow import _state_ticket

pytestmark = pytest.mark.component("git")

REPO = "csaf-toolkit"


def _git(ws, *args, check=True):
    return subprocess.run(
        ["git", *args], cwd=ws.root / REPO, check=check, capture_output=True, text=True
    )


def _branch(ws, tid):
    return next(
        b for b in _git(ws, "branch", "--format=%(refname:short)").stdout.split() if tid in b
    )


def _commit_on_develop(ws, name, text, message):
    (ws.root / REPO / name).write_text(text)
    _git(ws, "add", name)
    _git(ws, "commit", "-qm", message)


def _reviewed(ws, title, hook=None):
    desc = f"FAKE_HOOK: {hook}" if hook else title
    return ws.bd(
        REPO, "create", title, "-t", "task", "-l", "role:impl-simple",
        "--metadata", '{"test": "touch gate-marker"}', "-d", desc, "-p", "1",
    )["id"]  # fmt: skip


def _approvable(ws, test="touch gate-marker"):
    return ws.bd(
        REPO, "create", "Update readme", "-t", "docs", "-l", "role:arch",
        "--metadata", json.dumps({"test": test}), "-d", "Update readme", "-p", "1",
    )["id"]  # fmt: skip


def _reviews(ws):
    return {k: v for k, v in ws.issues(REPO).items() if v["title"].startswith("Review")}


def _markers(ws, name):
    return list(ws.root.rglob(name))


def _reviewer_dump(tmp_path):
    dump = tmp_path / "reviewer-log.txt"
    hook = tmp_path / "hook.py"
    hook.write_text(
        "import subprocess\n"
        "if p.splitlines()[0].find('code reviewer') >= 0:\n"
        "    out = subprocess.run(['git', 'log', '--format=%s'], capture_output=True, text=True)\n"
        f"    open({str(dump)!r}, 'w').write(out.stdout)\n"
    )
    return dump, hook


def test_base_moved_during_the_review_is_merged_before_the_reviewer_starts(workspace, tmp_path):
    ws = workspace()
    dump, hook = _reviewer_dump(tmp_path)
    tid = _reviewed(ws, "Fix defect", hook)
    ws.orch("run", "--max", "1")
    assert "awaiting-review" in ws.issues(REPO)[tid]["labels"]
    _commit_on_develop(ws, "other.txt", "x\n", "Unrelated change on develop")
    ws.orch("run", "--max", "1")
    assert "Unrelated change on develop" in dump.read_text()
    assert _git(ws, "merge-base", "--is-ancestor", "develop", _branch(ws, tid)).returncode == 0
    assert not _state_ticket(ws, REPO, tid).get("sendbacks")
    assert "ready-to-merge" in ws.issues(REPO)[tid]["labels"]


def test_conflicting_base_before_the_review_sends_the_implementer_back(workspace, tmp_path):
    ws = workspace()
    dump, hook = _reviewer_dump(tmp_path)
    tid = _reviewed(ws, "Update readme", hook)
    ws.orch("run", "--max", "1")
    (review,) = _reviews(ws)
    _commit_on_develop(ws, "README", "changed on develop\n", "Change readme on develop")
    ws.orch("run", "--max", "1")
    assert not dump.exists()
    issues = ws.issues(REPO)
    assert issues[review]["status"] == "closed"
    assert issues[tid]["status"] == "open"
    assert "awaiting-review" not in issues[tid]["labels"]
    st = _state_ticket(ws, REPO, tid)
    assert "Merging develop into" in st["findings"] and "conflicts in: README." in st["findings"]
    assert st["conflict_sendbacks"] == 1
    assert st["review_rounds"] == 0
    wt = ws.root / ".orch-worktrees" / REPO / tid
    r = subprocess.run(["git", "rev-parse", "-q", "--verify", "MERGE_HEAD"], cwd=wt)
    assert r.returncode != 0  # no merge left in progress


def test_conflicting_base_before_the_merge_gate_sends_the_ticket_back(workspace):
    ws = workspace()
    tid = _approvable(ws)
    ws.orch("run", "--max", "1")
    assert "ready-to-merge" in ws.issues(REPO)[tid]["labels"]
    _commit_on_develop(ws, "README", "changed on develop\n", "Change readme on develop")
    for m in _markers(ws, "gate-marker"):
        m.unlink()
    before = _git(ws, "rev-parse", "develop").stdout
    out = ws.approve_and_run(tid)
    assert "merged into" not in out
    assert not _markers(ws, "gate-marker")
    assert _git(ws, "rev-parse", "develop").stdout == before
    i = ws.issues(REPO)[tid]
    assert i["status"] == "open" and "ready-to-merge" not in i["labels"]
    st = _state_ticket(ws, REPO, tid)
    assert "conflicts in: README." in st["findings"]
    assert st["conflict_sendbacks"] == 1
    assert not st.get("sendbacks")


def test_moved_base_at_approve_runs_the_merge_gate_on_the_merged_tree(workspace, tmp_path):
    ws = workspace()
    cfg = ws.root / "sys" / "orch.toml"
    cfg.write_text(
        cfg.read_text(encoding="utf-8").replace(
            'require_approval = true\ntest_command = "true"',
            'require_approval = true\ntest_command = ""\nreuse_gate_results = false',
        ),
        encoding="utf-8",
    )
    runs, stale = tmp_path / "gate-runs", tmp_path / "stale-gate"
    tid = _approvable(ws, f"echo run >> {runs}; test -f other.txt || touch {stale}")
    ws.orch("run", "--max", "1")
    runs.unlink()
    stale.unlink(missing_ok=True)
    _commit_on_develop(ws, "other.txt", "x\n", "Add other.txt on develop")
    out = ws.approve_and_run(tid)
    assert "merged into" in out, out
    assert runs.exists()
    assert not stale.exists()
    assert ws.issues(REPO)[tid]["status"] == "closed"
