"""REQ-64: legacy `role:system-*` tickets in single-repo mode (no fallback mapping)."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

pytestmark = pytest.mark.component("ops")

LEGACY_ROLE = (
    '\n[roles.system-plan]\nlevel = "repo"\nkind = "plan"\ntool = "fake"\nprompt = "planner.md"\n'
)


def _calls(log):
    if not log.exists():
        return []
    lines = log.read_text(encoding="utf-8").splitlines()
    return [json.loads(x)["argv"] for x in lines if x.strip()]


def _in_progress(calls, tid):
    return [c for c in calls if c[:2] == ["update", tid] and ("in_progress" in c or "--claim" in c)]


def _run_once(ws, log):
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", "run", "--once"],
        cwd=ws.sys,
        env=os.environ | {"FAKE_BD_LOG": str(log)},
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _ticket(ws):
    return ws.bd("app", "create", "Plan legacy", "-t", "task", "-l", "role:system-plan", "-d", "x")[
        "id"
    ]


def test_req64_a_legacy_label_dispatches_when_role_defined_at_repo_level(workspace, tmp_path):
    ws = workspace(single=True, extra_roles=LEGACY_ROLE)
    tid = _ticket(ws)
    log = tmp_path / "bd.log"
    r = _run_once(ws, log)
    assert r.returncode == 0, r.stdout + r.stderr
    calls = _calls(log)
    assert any(
        "--claim" in c or ("--status" in c and c[c.index("--status") + 1] == "in_progress")
        for c in _in_progress(calls, tid)
    ), calls
    assert f"{tid} (app): starting fake" in r.stdout, r.stdout
    assert f"{tid}: plan done" in r.stdout, r.stdout


def test_req64_b_legacy_label_not_dispatched_without_repo_role(workspace, tmp_path):
    ws = workspace(single=True)
    tid = _ticket(ws)
    log = tmp_path / "bd.log"
    r = _run_once(ws, log)
    assert r.returncode == 0, r.stdout + r.stderr
    calls = _calls(log)
    assert not any("in_progress" in c for c in calls), calls
    issue = ws.issues("app")[tid]
    assert issue["status"] == "open"
    assert issue["labels"] == ["role:system-plan"]
