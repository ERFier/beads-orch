"""REQ-83: a bad role `tools` list fails closed at start (ADR-0016 Decision 3).

Offline: the real `orch` runs against the fake `bd` (call log in FAKE_BD_LOG).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys

import pytest

pytestmark = pytest.mark.e2e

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
        "-d", "TEST: true", "-p", "1",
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
