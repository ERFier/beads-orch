"""REQ-106 (j): no reviewer starts on a branch carrying another open unit's unmerged commits."""

from __future__ import annotations

import json
import os
import shutil

import pytest

from tests.e2e.test_flow import _state_ticket
from tests.e2e.test_flow_change_integration import REPO, _rev
from tests.e2e.test_req106_foreign_merge import _steal_hook
from tests.e2e.test_req_base_sync import _branch

pytestmark = pytest.mark.component("git")


def _holds(ws):
    """Text of every needs-human ticket (title, description, notes) in the repo."""
    return "\n".join(
        f"{i['title']}\n{i.get('description', '')}\n{i.get('notes', '')}\n{i.get('comments', '')}"
        for i in ws.issues(REPO).values()
        if "needs-human" in i["labels"]
    )


def _gate_ticket(ws, marker, hook=""):
    """A reviewed implementation ticket."""
    return ws.bd(
        REPO,
        "create",
        "Add thing",
        "-t",
        "feature",
        "-l",
        "role:impl-simple",
        "--metadata",
        json.dumps({"test": f"touch gate-marker; echo run >> {marker}"}),
        "-d",
        hook,
        "-p",
        "1",
    )["id"]


def _a_after_b(ws, tmp_path, a_hook):
    marker = tmp_path / "gate-runs"
    b = _gate_ticket(ws, marker)
    _passes(ws)
    assert "ready-to-merge" in ws.issues(REPO)[b]["labels"]
    a = _gate_ticket(ws, marker, a_hook(_branch(ws, b)))
    return a, b


def _passes(ws, n=3):
    out = ""
    for _ in range(n):
        out += ws.orch("run", "--once", "--max", "1")
    return out


def test_req106_foreign_review_refused(workspace, tmp_path):
    ws = workspace()
    a, b = _a_after_b(ws, tmp_path, lambda bb: f"FAKE_HOOK: {_steal_hook(tmp_path, bb)}")
    b_branch = _branch(ws, b)
    develop = _rev(ws, "develop")

    out = _passes(ws)

    assert f"foreign commits from {b_branch}" in out, out
    assert f"Review of {a}" in _holds(ws)
    assert "ready-to-merge" not in ws.issues(REPO)[a]["labels"]
    assert (_state_ticket(ws, REPO, a) or {}).get("conflict_sendbacks", 0) == 0
    assert _rev(ws, "develop") == develop


def test_req106_closed_other_unit_does_not_block_review(workspace, tmp_path):
    ws = workspace()
    a, b = _a_after_b(ws, tmp_path, lambda bb: f"FAKE_HOOK: {_steal_hook(tmp_path, bb)}")
    ws.bd(REPO, "close", b)

    _passes(ws)

    assert "ready-to-merge" in ws.issues(REPO)[a]["labels"]
    assert "foreign commits" not in _holds(ws)


def test_req106_failing_git_answer_refuses_review(workspace, tmp_path, monkeypatch):
    ws = workspace()
    marker = tmp_path / "gate-runs"
    _gate_ticket(ws, marker)
    _passes(ws)
    a = _gate_ticket(ws, marker)
    shim = tmp_path / "shim"
    shim.mkdir()
    (shim / "git").write_text(
        f'#!/bin/sh\nif [ "$1" = merge-base ] && [ "$2" = --all ]; then exit 2; fi\n'
        f'exec "{shutil.which("git")}" "$@"\n',
        encoding="utf-8",
    )
    (shim / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{shim}:{os.environ['PATH']}")
    develop = _rev(ws, "develop")

    out = _passes(ws)

    assert "ready-to-merge" not in ws.issues(REPO)[a]["labels"]
    assert "foreign commits not checked" in out
    assert f"Review of {a}" in _holds(ws)
    assert _rev(ws, "develop") == develop


def test_req106_defect_fix_child_merging_its_tester_parent_is_reviewed(workspace):
    ws = workspace()
    ws.orch("plan", "Users can delete their account")
    ws.cycle(5)
    release = next(i for i, x in ws.issues("sys").items() if "human-task" in x["labels"])
    ws.bd("sys", "close", release, "--reason", "Released")
    ws.cycle(3)

    toolkit = ws.issues(REPO)
    fix = next(x for x in toolkit.values() if x["title"].startswith("Fix defect found by"))
    assert fix["status"] == "closed"
    assert "foreign commits" not in _holds(ws)
