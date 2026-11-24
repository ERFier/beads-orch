"""REQ-19: the install check around agent runs (offline, fakes only)."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from tests.unit.test_req_install_check import HOOK, PLUGIN

pytestmark = pytest.mark.component("foundation")

# ---------------------------------------------------------------- (a) unit


# ---------------------------------------------------------------- (b)/(c) flow


@pytest.mark.parametrize(("mode", "part"), [("change", "version"), ("files", "files")])
def test_req19_b_changed_install_after_run(workspace, monkeypatch, tmp_path, mode, part):
    ws, tids = _setup(workspace, monkeypatch, tmp_path, mode)
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "run"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    out = r.stdout + r.stderr
    assert f"{tids[0]} (csaf-toolkit): starting" in out
    _assert_stopped(ws, tids, tmp_path, out, r.returncode, part)


def test_req19_c_second_fingerprint_raises_file_not_found(workspace, monkeypatch, tmp_path):
    ws, tids = _setup(workspace, monkeypatch, tmp_path, "raise")
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "run"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    out = r.stdout + r.stderr
    assert "FileNotFoundError" in out  # named in the detail, not as a traceback
    _assert_stopped(ws, tids, tmp_path, out, r.returncode, "FileNotFoundError")


def _setup(workspace, monkeypatch, tmp_path, mode):
    monkeypatch.setenv("FP_MODE", mode)
    monkeypatch.setenv("NH_LOG", str(tmp_path / "nh.log"))
    ws = workspace(plugin_files=["plugins/fp.py"])
    (ws.sys / "plugins").mkdir()
    (ws.sys / "plugins" / "fp.py").write_text(PLUGIN)
    hook = tmp_path / "hook.py"
    hook.write_text(HOOK)
    tids = [
        ws.bd(
            "csaf-toolkit",
            "create",
            title,
            "-t",
            "task",
            "-l",
            "role:impl-simple",
            "--metadata",
            json.dumps({"test": "true"}),
            "-d",
            f"FAKE_HOOK: {hook}",
            "-p",
            prio,
        )["id"]
        for title, prio in (("First", "1"), ("Second", "2"))
    ]
    return ws, tids


def _assert_stopped(ws, tids, tmp_path, out, rc, part):
    first, second = tids
    assert rc == 0, out
    assert "Traceback" not in out
    assert f"installation changed during run of {first}" in out
    issues = ws.issues("csaf-toolkit")
    assert issues[first]["status"] == "open"
    assert "needs-human" in issues[first]["labels"]
    # result not processed: no review ticket, nothing closed, no attempt counted
    assert not any(x["title"].startswith("Review") for x in issues.values())
    assert all(x["status"] == "open" for x in issues.values())
    state = ws.sys / ".orchestra" / "state.json"
    if state.exists():
        st = json.loads(state.read_text()).get("tickets", {}).get(f"csaf-toolkit:{first}")
        assert st is None or st.get("attempts", 0) == 0
    # the worktree is kept
    assert (ws.root / ".orch-worktrees" / "csaf-toolkit" / first).is_dir()
    # needs_human event names the ticket and the changed part
    nh = (tmp_path / "nh.log").read_text(encoding="utf-8")
    assert f"csaf-toolkit {first} " in nh and part in nh
    # the loop stops after that ticket
    assert f"{second} (csaf-toolkit): starting" not in out
    assert "needs-human" not in issues[second]["labels"]
