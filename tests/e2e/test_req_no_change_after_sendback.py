"""REQ-100 (cases a-f): an unchanged run after a send-back is never gated, reused or reviewed."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

from tests.e2e.test_flow import _state_ticket
from tests.e2e.test_req_no_change import _clear, _markers, _reviews, _sent_back

pytestmark = pytest.mark.component("change")

MSG = "no change after send-back"


def _approve_and_merge(ws, tid):
    """orch approve and the loop pass that merges; dispatch is paused so a send-back is not retried."""
    ws.orch("pause", "fake")
    try:
        return ws.orch("approve", tid) + ws.orch("run", "--once")
    finally:
        ws.orch("unpause", "fake")


def _commit_on_base(ws, name="other.txt"):
    toolkit = ws.root / "csaf-toolkit"
    (toolkit / name).write_text("new\n")
    for args in (["add", name], ["commit", "-qm", "base"]):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@e", *args], cwd=toolkit, check=True
        )


def _edit_state(ws, tid, **fields):
    f = ws.sys / ".orchestra" / "state.json"
    data = json.loads(f.read_text())
    st = data["tickets"][f"csaf-toolkit:{tid}"]
    for k, v in fields.items():
        if v is None:
            st.pop(k, None)
        else:
            st[k] = v
    f.write_text(json.dumps(data))


def _fails(st):
    return [h for h in st["history"] if h.endswith(MSG)]


def test_req100_a_unchanged_run_is_not_gated_reused_or_reviewed(workspace):
    ws = workspace()
    tid = _sent_back(ws)
    reviews = len(_reviews(ws))
    out = ws.orch("run", "--once")
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert _fails(st)
    assert st["attempts"] >= 1
    assert not _markers(ws, "attempt-gate-ran")
    assert "gate skipped" not in out
    assert len(_reviews(ws)) == reviews
    assert "ready-to-merge" not in ws.issues("csaf-toolkit")[tid]["labels"]


def test_req100_b_moved_base_merges_and_gates(workspace):
    ws = workspace()
    tid = _sent_back(ws)
    _commit_on_base(ws)
    ws.orch("run", "--once")
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert not _fails(st)
    assert _markers(ws, "attempt-gate-ran")
    assert st.get("sent_back") is None  # the repository stores a cleared field as None


def test_req100_c_changed_file_gates_and_removes_sent_back(workspace):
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
    (Path(wt) / "extra.txt").write_text("edited by hand\n")
    ws.orch("run", "--once")
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert not _fails(st)
    assert _markers(ws, "attempt-gate-ran")
    assert st.get("sent_back") is None  # the repository stores a cleared field as None


def test_req100_d_repeated_unchanged_runs_fail_then_escalate(workspace):
    ws = workspace()
    tid = _sent_back(ws)
    reviews = len(_reviews(ws))
    out = ws.orch("run", "--once")
    st = _state_ticket(ws, "csaf-toolkit", tid)
    # a second unchanged run is another failed attempt (max_attempts = 2), then the usual
    # escalation: arch has no escalate_to, so the ticket needs a human
    assert len(_fails(st)) == st["attempts"] == 2
    assert "needs-human" in ws.issues("csaf-toolkit")[tid]["labels"]
    assert "too many failed attempts" in out
    assert not _markers(ws, "attempt-gate-ran")
    assert "gate skipped" not in out
    assert len(_reviews(ws)) == reviews


@pytest.mark.parametrize(
    "bad",
    ["x", {"tree": 7, "base": "b"}, {"tree": "t"}],
)
def test_req100_e_malformed_or_missing_sent_back_never_fires(workspace, bad):
    ws = workspace()
    tid = _sent_back(ws)
    _edit_state(ws, tid, sent_back=bad)
    out = ws.orch("run", "--once")
    assert "Traceback" not in out
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert not _fails(st)
    assert st.get("sent_back") is None  # the repository stores a cleared field as None
    assert _markers(ws, "attempt-gate-ran")


def test_req100_f_failed_rev_parse_stores_no_sent_back(workspace, monkeypatch, tmp_path):
    ws = workspace()
    real_git = shutil.which("git")
    shim_dir = tmp_path / "shim"
    shim_dir.mkdir()
    flag = tmp_path / "fail-rev-parse"
    shim = shim_dir / "git"
    shim.write_text(
        f'#!/bin/sh\nif [ -e "{flag}" ] && [ "$1" = rev-parse ]; then\n'
        f'case "$2" in HEAD^{{tree}}|refs/heads/*) exit 128;; esac\nfi\n'
        f'exec "{real_git}" "$@"\n'
    )
    shim.chmod(shim.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{shim_dir}{os.pathsep}{os.environ['PATH']}")
    # the merge gate fails and sends the ticket back while rev-parse fails
    tid = _sent_back_without_record(ws, flag)
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert st.get("sent_back") is None  # the repository stores a cleared field as None
    assert st.get("sendbacks", 0) >= 1
    flag.unlink()
    _clear(ws, "attempt-gate-ran")
    reviews = len(_reviews(ws))
    ws.orch("run", "--once")
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert not _fails(st)
    assert _markers(ws, "attempt-gate-ran")
    assert len(_reviews(ws)) >= reviews


def _sent_back_without_record(ws, flag):
    """Like _sent_back, minus its assertion that a record exists."""
    from tests.e2e.test_req_no_change import _set_keys

    _set_keys(ws, 'test_command = "false"')
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "--metadata",
        '{"test": "touch attempt-gate-ran"}',
        "-p",
        "1",
    )["id"]
    return _approve_with_shim(ws, tid, flag)


def _approve_with_shim(ws, tid, flag):
    ws.orch("run", "--once")
    ws.orch("pause", "fake")
    try:
        ws.orch("approve", tid)  # records the approval while rev-parse still works
        flag.write_text("")
        ws.orch("run", "--once")
    finally:
        ws.orch("unpause", "fake")
    return tid
