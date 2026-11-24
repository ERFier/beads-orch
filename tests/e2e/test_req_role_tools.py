"""REQ-83: a bad role `tools` list fails closed at start (ADR-0016 Decision 3).

Offline: the real `orch` runs against the fake `bd` (call log in FAKE_BD_LOG).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time

import pytest

from tests.conftest import PROC_DEADLINE
from tests.e2e.test_flow import _OutputWatcher, _send_interrupt, _start_orch_bg, _wait_state_exists

pytestmark = pytest.mark.component("runner")

READS = {"list", "show", "ready", "children", "memories", "search", "dep"}

BAD_ROLE_TOOLS = [
    pytest.param('tool = "fake"\ntools = ["qwen"]', "sets both tool and tools", id="both"),
    pytest.param("tools = []", "non-empty list", id="empty"),
    pytest.param('tools = "codex"', "non-empty list", id="string"),
    pytest.param('tools = ["fake", 1]', "non-empty list", id="non-string"),
    pytest.param('tools = [""]', "non-empty list", id="empty-name"),
    pytest.param('tools = ["nope"]', "undefined tool 'nope'", id="undefined"),
    pytest.param('tools = ["fake", "fake"]', "lists 'fake' twice", id="duplicate"),
]


def _set_role_tool(ws, role, body):
    """Replace the `tool = ...` line of one role in the workspace's orch.toml."""
    p = ws.sys / "orch.toml"
    text = p.read_text(encoding="utf-8")
    new, n = re.subn(
        rf"(\[roles\.{role}\]\n(?:(?!\[).*\n)*?)tool = \"[^\"]*\"\n",
        lambda m: m.group(1) + body + "\n",
        text,
        count=1,
    )
    assert n == 1
    p.write_text(new, encoding="utf-8")


def _bd_writes(log):
    if not log.exists():
        return []
    calls = [json.loads(x)["argv"] for x in log.read_text(encoding="utf-8").splitlines()]
    return [c for c in calls if c and c[0] not in READS]


def _orch(ws, *args):
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", *args], cwd=ws.sys, capture_output=True, text=True
    )


@pytest.mark.parametrize(("body", "needle"), BAD_ROLE_TOOLS)
def test_req83_bad_role_tools_refused_at_start_without_write(
    workspace, tmp_path, monkeypatch, body, needle
):
    ws = workspace()
    _set_role_tool(ws, "test", body)
    tid = ws.bd(
        "csaf-toolkit", "create", "Update readme", "-t", "docs", "-l", "role:test",
        "--metadata", '{"test": "true"}', "-p", "1",
    )["id"]  # fmt: skip
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    for args in (("status",), ("run", "--once")):
        r = _orch(ws, *args)
        assert r.returncode == 2, (args, r.stdout, r.stderr)
        assert "[roles.test]" in r.stderr
        assert needle in r.stderr
    assert _bd_writes(log) == []
    assert ws.issues("csaf-toolkit")[tid]["status"] == "open"
    wt_root = ws.root / ".orch-worktrees"
    assert not wt_root.exists() or not any(wt_root.iterdir())


# ------------------------------------------------- REQ-83 (c) reload, next run uses the old tool


def _wait_ready_to_merge(ws, tid, out, timeout=60):
    deadline = time.monotonic() + timeout
    while "ready-to-merge" not in ws.issues("csaf-toolkit")[tid]["labels"]:
        if time.monotonic() > deadline:
            raise TimeoutError(f"{tid} never became ready-to-merge:\n{out.text()}")
        time.sleep(0.1)


def test_req83_c_reload_with_undefined_tool_keeps_roles_and_next_run_uses_old_tool(workspace):
    """REQ-83 (c): `config reload failed` is logged and the next run still uses the old tool."""
    ws = workspace()
    _set_role_tool(ws, "arch", 'tool = "qwen"')
    p = _start_orch_bg(ws, "run")
    out = _OutputWatcher(p)
    _wait_state_exists(ws)
    _set_role_tool(ws, "arch", 'tools = ["nope"]')
    out.wait_for("config reload failed")
    tid = ws.bd(
        "csaf-toolkit", "create", "Update readme", "-t", "docs", "-l", "role:arch",
        "--metadata", '{"test": "true"}', "-p", "1",
    )["id"]  # fmt: skip
    _wait_ready_to_merge(ws, tid, out)
    assert p.poll() is None, "orch exited"
    _send_interrupt(p)
    p.wait(timeout=PROC_DEADLINE)
    text = out.text() + p.stderr.read()

    failed = [ln for ln in text.splitlines() if "config reload failed" in ln]
    assert failed and "[roles.arch]" in failed[0] and "'nope'" in failed[0]
    assert "config reloaded" not in text
    assert "qwen" in text
    assert "starting qwen" in text
    assert "starting nope" not in text
    trailers = subprocess.run(
        ["git", "log", "--all", "--format=%B"],
        cwd=ws.root / "csaf-toolkit",
        capture_output=True,
        text=True,
    ).stdout
    assert "Qwen3.8 27B" in trailers
    assert "Fake Model" not in trailers
