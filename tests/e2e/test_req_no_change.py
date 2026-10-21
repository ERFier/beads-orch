"""REQ-100: a work run that leaves the same tree on an unmoved base after a send-back fails."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests.e2e.test_flow import _state_ticket


def _approve_and_merge(ws, tid):
    """orch approve and the loop pass that merges; dispatch is paused so a send-back is not retried."""
    ws.orch("pause", "fake")
    try:
        return ws.orch("approve", tid) + ws.orch("run", "--once")
    finally:
        ws.orch("unpause", "fake")


def _set_keys(ws, keys):
    path = ws.root / "sys" / "orch.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            'require_approval = true\ntest_command = "true"',
            "require_approval = true\n" + keys,
        ),
        encoding="utf-8",
    )


def _markers(ws, name):
    return list(ws.root.rglob(name))


def _clear(ws, name):
    for m in _markers(ws, name):
        m.unlink()


def _sent_back(ws):
    """A ticket sent back by a failing merge gate; its attempt gate drops a marker per run."""
    _set_keys(ws, 'test_command = "false"')
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "-d",
        "TEST: touch attempt-gate-ran",
        "-p",
        "1",
    )["id"]
    ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]
    _approve_and_merge(ws, tid)
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert isinstance(st["sent_back"], dict)
    _clear(ws, "attempt-gate-ran")
    return tid


def _reviews(ws):
    return [i for i in ws.issues("csaf-toolkit").values() if i["title"].startswith("Review")]


def test_implementer_changes_nothing(workspace):
    ws = workspace()
    tid = _sent_back(ws)
    reviews = len(_reviews(ws))
    out = ws.orch("run", "--once")
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert any("no change after send-back" in h for h in st["history"]), st["history"]
    # `run --once` retries the reopened ticket, so every unchanged run is one more failed attempt
    n = [h for h in st["history"] if h.endswith("no change after send-back")]
    assert n and st["attempts"] == len(n)
    assert isinstance(st["sent_back"], dict)
    assert not _markers(ws, "attempt-gate-ran")
    assert len(_reviews(ws)) == reviews
    assert "gate skipped" not in out


def test_base_moved(workspace):
    ws = workspace()
    tid = _sent_back(ws)
    toolkit = ws.root / "csaf-toolkit"
    (toolkit / "other.txt").write_text("new\n")
    for args in (["add", "other.txt"], ["commit", "-qm", "base"]):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@e", *args], cwd=toolkit, check=True
        )
    ws.orch("run", "--once")
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert not any("no change after send-back" in h for h in st["history"])
    assert _markers(ws, "attempt-gate-ran")
    assert "sent_back" not in st
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]


def test_run_that_changes_a_file_runs_gate_and_clears_sent_back(workspace):
    ws = workspace()
    tid = _sent_back(ws)
    out = subprocess.run(
        ["git", "worktree", "list", "--porcelain"],
        cwd=ws.root / "csaf-toolkit",
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    wt = next(
        ln.split(" ", 1)[1] for ln in out.splitlines() if ln.startswith("worktree ") and tid in ln
    )
    # The fake agent rewrites README unchanged; an extra file in the worktree: commit_all makes it a changed tree.
    (Path(wt) / "extra.txt").write_text("edited by hand\n")
    ws.orch("run", "--once")
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert _markers(ws, "attempt-gate-ran")
    assert "sent_back" not in st


@pytest.mark.parametrize("bad", ["x", {"tree": 7, "base": "b"}])
def test_malformed_sent_back_does_not_fire_or_raise(workspace, bad):
    ws = workspace()
    tid = _sent_back(ws)
    f = ws.sys / ".orchestra" / "state.json"
    data = json.loads(f.read_text())
    data["tickets"][f"csaf-toolkit:{tid}"]["sent_back"] = bad
    f.write_text(json.dumps(data))
    out = ws.orch("run", "--once")
    assert "Traceback" not in out
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert not any("no change after send-back" in h for h in st["history"])
    assert "sent_back" not in st
    assert _markers(ws, "attempt-gate-ran")
