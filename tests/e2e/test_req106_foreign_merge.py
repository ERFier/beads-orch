"""REQ-106 (j): a merge whose head carries another open unit's unmerged commits is refused."""

from __future__ import annotations

import json
import os
import shutil

import pytest

from tests.e2e.test_flow import _state_ticket
from tests.e2e.test_flow_change_integration import (
    BRANCH,
    KEY,
    REPO,
    _configure,
    _drive_to_epic,
    _plan,
    _rev,
    _state,
    _titled,
)
from tests.e2e.test_flow_change_integration import (
    _git as _repo_git,
)
from tests.e2e.test_req_base_sync import _branch, _git, _hook

pytestmark = pytest.mark.component("git")


def _gate_ticket(ws, marker, hook=""):
    """A ticket whose gate records every run in `marker`."""
    return ws.bd(
        REPO,
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "--metadata",
        json.dumps({"test": f"touch gate-marker; echo run >> {marker}"}),
        "-d",
        hook,
        "-p",
        "1",
    )["id"]


def _steal_hook(tmp_path, b_branch):
    """A's agent merges B's branch into its own and reverts B's files."""
    return _hook(
        tmp_path,
        "import subprocess\n"
        f"subprocess.run(['git','merge','--no-edit','{b_branch}'],check=True)\n"
        "subprocess.run(['git','checkout','HEAD^1','--','.'],check=True)\n"
        "subprocess.run(['git','rm','-q','--ignore-unmatch','fake-change-*.txt'])\n"
        "subprocess.run(['git','commit','-qam','Revert B'],check=False)\n",
    )


def _reviewed(ws, tid):
    labels = ws.issues(REPO)[tid]["labels"]
    assert "ready-to-merge" in labels, labels


def test_req106_foreign_merge_refused(workspace, tmp_path):
    ws = workspace()
    marker = tmp_path / "gate-runs"
    b = _gate_ticket(ws, marker)
    ws.orch("run", "--once", "--max", "1")
    _reviewed(ws, b)
    b_branch = _branch(ws, b)
    a = _gate_ticket(ws, marker, f"FAKE_HOOK: {_steal_hook(tmp_path, b_branch)}")
    ws.orch("run", "--once", "--max", "1")
    _reviewed(ws, a)
    develop = _rev(ws, "develop")
    sendbacks = _state_ticket(ws, REPO, a).get("conflict_sendbacks", 0)
    runs = marker.read_text().count("run") if marker.exists() else 0

    out = ws.approve_and_run(a)

    after = ws.issues(REPO)[a]
    assert _rev(ws, "develop") == develop
    assert "needs-human" in after["labels"] and "ready-to-merge" in after["labels"]
    assert after["status"] != "closed"
    assert f"merge blocked (foreign): foreign commits from {b_branch}" in out, out
    assert _state_ticket(ws, REPO, a).get("conflict_sendbacks", 0) == sendbacks
    assert (marker.read_text().count("run") if marker.exists() else 0) == runs

    # A's branch carries B's commits, so B waits behind A (the check is symmetric); the
    # human drops A, then B merges
    ws.bd(REPO, "close", a)
    ws.approve_and_run(b)
    assert f"fake-change-{b}.txt" in _git(ws, "ls-tree", "-r", "--name-only", "develop").stdout


def test_req106_member_with_only_its_own_commits_merges_into_the_integration_branch(workspace):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    develop = _rev(ws, "develop")
    out = ""
    for _ in range(12):
        out += ws.orch("run", "--once")
        if any(x["status"] == "closed" for x in _titled(ws, "Implement spec task").values()):
            break
    assert f"merged into {REPO}/{BRANCH}" in out
    assert "foreign commits" not in out
    assert _rev(ws, "develop") == develop


def test_req106_change_carrying_an_open_ticket_is_refused(workspace, tmp_path):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    epic = _drive_to_epic(ws)
    eid = epic["id"]
    other = _gate_ticket(ws, tmp_path / "gate-runs")
    ws.orch("run", "--once", "--max", "1")
    _reviewed(ws, other)
    # the change's integration branch picks up the open non-member ticket's commits
    _repo_git(ws, "switch", "-q", "--detach", BRANCH)
    _repo_git(ws, "merge", "-q", "--no-edit", _branch(ws, other))
    _repo_git(ws, "update-ref", f"refs/heads/{BRANCH}", "HEAD")
    _repo_git(ws, "switch", "-q", "develop")
    develop = _rev(ws, "develop")
    head = _rev(ws, BRANCH)

    out = ws.approve_and_run(eid)

    after = ws.issues(REPO)[eid]
    assert f"merge blocked (foreign): foreign commits from {_branch(ws, other)}" in out, out
    assert {"ready-to-merge", "needs-human"} <= set(after["labels"])
    assert after["status"] != "closed"
    assert _rev(ws, "develop") == develop
    assert _rev(ws, BRANCH) == head
    assert _state(ws)["specs"][KEY]["change_merge"] != "merged"


def test_req106_failing_git_answer_refuses(workspace, tmp_path, monkeypatch):
    ws = workspace()
    marker = tmp_path / "gate-runs"
    _gate_ticket(ws, marker)
    ws.orch("run", "--once", "--max", "1")
    a = _gate_ticket(ws, marker)
    ws.orch("run", "--once", "--max", "1")
    _reviewed(ws, a)
    develop = _rev(ws, "develop")
    runs = marker.read_text().count("run")
    shim = tmp_path / "shim"
    shim.mkdir()
    real = shutil.which("git")
    (shim / "git").write_text(
        f'#!/bin/sh\nif [ "$1" = merge-base ] && [ "$2" = --all ]; then exit 2; fi\n'
        f'exec "{real}" "$@"\n',
        encoding="utf-8",
    )
    (shim / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{shim}:{os.environ['PATH']}")

    out = ws.approve_and_run(a)

    assert "merge blocked (foreign): foreign commits not checked" in out, out
    assert _rev(ws, "develop") == develop
    assert marker.read_text().count("run") == runs
    assert "needs-human" in ws.issues(REPO)[a]["labels"]


def test_req106_replanned_ticket_with_its_own_mini_change_branch_merges(workspace, monkeypatch):
    """The replanned ticket's head holds its open mini-change integration branch: not foreign."""
    monkeypatch.setenv("ORCH_TEST_FAKE_BD", "python")
    monkeypatch.setenv("FAKE_REPLAN_SPLIT", "1")
    ws = workspace()
    _configure(ws)
    bug = ws.bd(REPO, "create", "Broken thing", "-t", "bug", "-l", "role:impl-simple")["id"]
    ws.bd(REPO, "update", bug, "--set-metadata", f"test=test -f fake-change-{bug}.1.txt")
    branch = f"fix/replan-{bug}"
    for _ in range(40):
        ws.orch("run", "--once")
        if "ready-to-merge" in ws.issues(REPO)[bug]["labels"]:
            break
    assert "ready-to-merge" in ws.issues(REPO)[bug]["labels"]
    own = _state(ws)["tickets"][f"{REPO}:{bug}"]["branch"]
    _repo_git(ws, "merge-base", "--is-ancestor", branch, own)
    develop = _rev(ws, "develop")

    out = ws.approve_and_run(bug)

    assert "foreign commits" not in out, out
    assert _rev(ws, "develop") != develop
    assert ws.issues(REPO)[bug]["status"] == "closed"
