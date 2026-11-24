"""End to end: a quota on the first listed tool moves a ticket to the second (REQ-93 e, ADR-0016).

Role `impl-complex` lists `t-claude` (`claude-code`, anthropic) then `t-codex` (`codex`, openai),
both running the fake agent. The first ticket hits `quota` on `t-claude` and is finished on
`t-codex`; after `orch unpause` a second ticket runs on `t-claude`.
"""

from __future__ import annotations

import json
import re
import subprocess

import pytest

pytestmark = pytest.mark.component("runner")

DB = "csaf-toolkit"
TOOLS = """
[tools.t-claude]
agent = "claude-code"
cmd = ["agent", "-p", "{prompt}"]
coauthor = "Claude Test <claude@example.invalid>"

[tools.t-codex]
agent = "codex"
cmd = ["agent", "-p", "{prompt}"]
coauthor = "Codex Test <codex@example.invalid>"
"""


def _ws(workspace):
    ws = workspace()
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8") + TOOLS
    text = re.sub(
        r'(\[roles\.impl-complex\]\n(?:.*\n)*?)tool = "fake"',
        r'\1tools = ["t-claude", "t-codex"]',
        text,
        count=1,
    )
    text = text.replace(
        'require_approval = true\ntest_command = "true"\nadr_dir',
        'require_approval = false\ntest_command = "true"\nadr_dir',
        1,
    )
    toml.write_text(text, encoding="utf-8")
    return ws


def _ticket(ws, title, marker=""):
    return ws.bd(
        DB,
        "create",
        title,
        "-t",
        "task",
        "-l",
        "role:impl-complex",
        "--metadata",
        '{"test": "true"}',
        "-d",
        f"{marker}",
    )["id"]


def _state(ws):
    return json.loads((ws.sys / ".orchestra" / "state.json").read_text(encoding="utf-8"))


def _ran_tools(ws, tid):
    logs = sorted(
        (ws.sys / ".orchestra" / "logs").glob(f"{DB}__{tid}__*"), key=lambda p: p.stat().st_mtime_ns
    )
    return [p.name.split("__")[2] for p in logs]


def _trailers_of(ws, tid):
    """Commit bodies (merges excluded) on any branch that mention the ticket."""
    out = subprocess.run(
        ["git", "log", "--all", "--no-merges", "--format=%B%x00"],
        cwd=ws.root / DB,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout
    return [b for b in out.split("\0") if f"Ticket: {tid}" in b]


def test_quota_switches_to_the_second_tool_then_unpause_returns_to_the_first(workspace):
    ws = _ws(workspace)
    first = _ticket(ws, "Update readme", "FAKE_FAIL: quota")

    out = ws.orch("run", "--once")
    assert f"{first}: quota anthropic until " in out
    assert f"{first}: switching t-claude → t-codex" in out
    assert out.count("switching") == 1
    assert "anthropic" in _state(ws)["paused"]
    assert "openai" not in _state(ws)["paused"]

    # done on the second tool, merged, with zero attempts and that tool's trailer
    issue = ws.issues(DB)[first]
    assert issue["status"] == "closed", out
    assert "needs-human" not in issue["labels"]
    assert _ran_tools(ws, first) == ["t-claude", "t-codex"]
    st = _state(ws)["tickets"][f"{DB}:{first}"]
    assert st["attempts"] == 0
    assert not [h for h in st.get("history", []) if not h.startswith("Merged into ")]
    assert st["session"]["tool"] == "t-codex"
    bodies = "\n".join(_trailers_of(ws, first))
    assert "Co-Authored-By: Codex Test <codex@example.invalid>" in bodies
    assert "Claude Test" not in bodies

    # anthropic is still paused: a ticket created now would go to t-codex, so lift the pause first
    assert ws.orch("unpause", "anthropic").strip() == "unpaused anthropic (quota)"
    assert "anthropic" not in _state(ws)["paused"]
    second = _ticket(ws, "Fix defect in parser")
    out = ws.orch("run", "--once")
    assert ws.issues(DB)[second]["status"] == "closed", out
    assert _ran_tools(ws, second) == ["t-claude"]
    assert f"{second}: switching" not in out
    assert _state(ws)["tickets"][f"{DB}:{second}"]["attempts"] == 0
    bodies = "\n".join(_trailers_of(ws, second))
    assert "Co-Authored-By: Claude Test <claude@example.invalid>" in bodies
    assert "Codex Test" not in bodies
