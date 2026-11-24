"""REQ-98 (ADR-0018 Decision 4): a review or the merge gate only runs on a branch that contains the base.

Cases (a)-(d) are offline flows on the `workspace` fixture, (e)-(g) are `ensure_base` on a temporary
git repo. Some are also proved in tests/test_req_base_check.py and tests/test_gitops.py; these
variants add the reviewer-start counter, the gate-skipped line and the rendered path text.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from tests.e2e.test_flow import _state_ticket
from tests.integration.test_req_base_containment import (
    REPO,
    _approvable,
    _branch,
    _commit_on_develop,
    _git,
    _pending_review,
    _reviewer_hook,
    _reviews,
)

pytestmark = pytest.mark.component("git")


def test_req98_a_nonconflicting_base_move_is_in_head_when_the_reviewer_starts(workspace, tmp_path):
    ws = workspace()
    starts, dump, hook = _reviewer_hook(tmp_path)
    tid = _pending_review(ws, "Fix defect", hook)
    assert not starts.exists()
    _commit_on_develop(ws, "other.txt", "x\n", "Unrelated change on develop")
    ws.orch("run", "--max", "1")
    assert starts.read_text().count("start") == 1
    assert "Unrelated change on develop" in dump.read_text()
    assert _git(ws, "merge-base", "--is-ancestor", "develop", _branch(ws, tid)).returncode == 0
    assert not _state_ticket(ws, REPO, tid).get("sendbacks")


def test_req98_b_conflicting_base_move_supersedes_the_review_and_starts_no_reviewer(
    workspace, tmp_path, monkeypatch
):
    ws = workspace()
    starts, dump, hook = _reviewer_hook(tmp_path)
    tid = _pending_review(ws, "Update readme", hook)
    (review,) = _reviews(ws)
    bd_log = tmp_path / "bd-calls.jsonl"
    monkeypatch.setenv("FAKE_BD_LOG", str(bd_log))
    _commit_on_develop(ws, "README", "changed on develop\n", "Change readme on develop")
    ws.orch("run", "--max", "1")
    assert not starts.exists() and not dump.exists()  # no reviewer start
    issues = ws.issues(REPO)
    assert issues[review]["status"] == "closed"
    closes = [json.loads(ln)["argv"] for ln in bd_log.read_text().splitlines()]
    assert any(
        a[:2] == ["close", review] and any(x.startswith("Superseded:") for x in a) for a in closes
    )
    assert issues[tid]["status"] == "open"
    assert "awaiting-review" not in issues[tid]["labels"]
    st = _state_ticket(ws, REPO, tid)
    assert "README" in st["findings"]
    assert st["conflict_sendbacks"] == 1
    assert st["review_rounds"] == 0
    wt = ws.root / ".orch-worktrees" / REPO / tid
    head = subprocess.run(["git", "rev-parse", "-q", "--verify", "MERGE_HEAD"], cwd=wt)
    assert head.returncode != 0  # no merge left in progress


def test_req98_c_approved_ticket_conflicting_with_the_base_runs_no_merge_gate(workspace):
    ws = workspace()
    tid = _approvable(ws)
    ws.orch("run", "--max", "1")
    assert "ready-to-merge" in ws.issues(REPO)[tid]["labels"]
    _commit_on_develop(ws, "README", "changed on develop\n", "Change readme on develop")
    for m in ws.root.rglob("gate-marker"):
        m.unlink()
    before = _git(ws, "rev-parse", "develop").stdout
    out = ws.approve_and_run(tid)
    assert "merged into" not in out
    assert not list(ws.root.rglob("gate-marker"))  # merge gate never ran
    assert _git(ws, "rev-parse", "develop").stdout == before
    i = ws.issues(REPO)[tid]
    assert i["status"] == "open" and "ready-to-merge" not in i["labels"]
    st = _state_ticket(ws, REPO, tid)
    assert "README" in st["findings"]
    assert st["conflict_sendbacks"] == 1
    assert not st.get("sendbacks")


def test_req98_d_nonconflicting_moved_base_runs_the_merge_gate_on_the_merged_tree(
    workspace, tmp_path
):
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
    tid = ws.bd(
        REPO, "create", "Update readme", "-t", "docs", "-l", "role:arch", "-p", "1",
        "--metadata", json.dumps({"test": f"echo run >> {runs}; test -f other.txt || touch {stale}"}),
    )["id"]  # fmt: skip
    ws.orch("run", "--max", "1")
    runs.unlink()
    stale.unlink(missing_ok=True)
    _commit_on_develop(ws, "other.txt", "x\n", "Add other.txt on develop")
    out = ws.approve_and_run(tid)
    assert "merged into" in out, out
    assert "gate skipped" not in out
    assert runs.read_text().count("run") == 1  # the gate ran, on a tree with other.txt
    assert not stale.exists()
    assert ws.issues(REPO)[tid]["status"] == "closed"
