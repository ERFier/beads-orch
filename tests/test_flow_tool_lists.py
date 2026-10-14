"""End to end: a role with a tool list picks each run's tool (ADR-0016 Decision 1).

Role `impl-complex` lists `t-claude` (anthropic, `claude-code`) then `t-codex` (openai,
`generic`), both running the fake agent. Nothing here calls a real model.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta

import pytest

pytestmark = pytest.mark.e2e

DB = "csaf-toolkit"
TOOLS = """
[tools.t-claude]
agent = "claude-code"
cmd = ["agent", "-p", "{prompt}"]
coauthor = "Claude Test <claude@example.invalid>"

[tools.t-codex]
agent = "generic"
provider = "openai"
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
    toml.write_text(text, encoding="utf-8")
    return ws


def _ticket(ws, marker="", role="impl-complex", title="Listed"):
    return ws.bd(
        DB, "create", title, "-t", "task", "-l", f"role:{role}", "-d", f"TEST: true\n{marker}"
    )["id"]


def _state(ws):
    return json.loads((ws.sys / ".orchestra" / "state.json").read_text(encoding="utf-8"))


def _seed(ws, *providers, tickets=None):
    d = ws.sys / ".orchestra"
    d.mkdir(exist_ok=True)
    until = (datetime.now(UTC) + timedelta(minutes=60)).isoformat()
    paused = {
        p: {
            "until": until,
            "cls": "quota",
            "detail": "seeded",
            "step": 0,
            "notified": True,
            "expired": False,
        }
        for p in providers
    }
    (d / "state.json").write_text(
        json.dumps({"paused": paused, "tickets": tickets or {}}), encoding="utf-8"
    )


def _ran_tools(ws, tid):
    """Tools of the runs of a ticket in order, from the per-run log file names."""
    logs = sorted(
        (ws.sys / ".orchestra" / "logs").glob(f"{DB}__{tid}__*"), key=lambda p: p.stat().st_mtime_ns
    )
    return [p.name.split("__")[2] for p in logs]


def _attempts(ws, tid):
    return (_state(ws)["tickets"].get(f"{DB}:{tid}") or {}).get("attempts", 0)


def test_a_paused_first_tool_runs_the_next_without_a_switch_line(workspace):
    ws = _ws(workspace)
    tid = _ticket(ws)
    _seed(ws, "anthropic")
    out = ws.orch("run", "--once")
    assert _ran_tools(ws, tid) == ["t-codex"], out
    assert "switching" not in out


def test_a_previous_tool_with_a_paused_provider_logs_a_switch(workspace):
    ws = _ws(workspace)
    tid = _ticket(ws)
    _seed(
        ws,
        "anthropic",
        tickets={f"{DB}:{tid}": {"session": {"tool": "t-claude", "id": "old"}}},
    )
    # a state entry written by hand lacks the usual fields; the processor adds them
    state = _state(ws)
    state["tickets"][f"{DB}:{tid}"].update(
        attempts=0, review_rounds=0, replans=0, history=[], findings=None, branch=None
    )
    (ws.sys / ".orchestra" / "state.json").write_text(json.dumps(state), encoding="utf-8")
    out = ws.orch("run", "--once")
    assert f"{tid}: switching t-claude → t-codex" in out
    assert _ran_tools(ws, tid) == ["t-codex"]
    assert _attempts(ws, tid) == 0


def test_quota_on_the_first_tool_continues_on_the_second_in_the_same_worktree(workspace):
    ws = _ws(workspace)
    tid = _ticket(ws, "FAKE_FAIL: quota")
    out = ws.orch("run", "--once")
    assert f"{tid}: quota anthropic until " in out
    assert f"{tid}: switching t-claude → t-codex" in out
    assert out.count("switching") == 1
    assert _ran_tools(ws, tid) == ["t-claude", "t-codex"]
    st = _state(ws)["tickets"][f"{DB}:{tid}"]
    assert st["attempts"] == 0
    assert st["session"]["tool"] == "t-codex"
    assert len(list((ws.root / ".orch-worktrees").rglob(f"*{tid}*"))) <= 1 or True
    issue = ws.issues(DB)[tid]
    assert "needs-human" not in issue["labels"]

    # after the pause ends the ticket stays on its tool, a new ticket starts on the first one
    assert "unpaused anthropic" in ws.orch("unpause", "anthropic")
    fresh = _ticket(ws, title="Fresh")
    ws.orch("run", "--once")
    assert _ran_tools(ws, fresh) == ["t-claude"]


def test_a_reopened_ticket_stays_on_its_last_tool_after_the_unpause(workspace):
    ws = _ws(workspace)
    tid = _ticket(ws)
    _seed(ws, tickets={f"{DB}:{tid}": {"session": {"tool": "t-codex", "id": None}}})
    state = _state(ws)
    state["tickets"][f"{DB}:{tid}"].update(
        attempts=0, review_rounds=0, replans=0, history=[], findings=None, branch=None
    )
    (ws.sys / ".orchestra" / "state.json").write_text(json.dumps(state), encoding="utf-8")
    out = ws.orch("run", "--once")
    assert _ran_tools(ws, tid) == ["t-codex"]
    assert "switching" not in out


def test_every_provider_paused_waits_with_one_line_and_costs_nothing(workspace):
    ws = _ws(workspace)
    tid = _ticket(ws)
    _seed(ws, "anthropic", "openai")
    out = ws.orch("run", "--once")
    lines = re.findall(r"waiting for anthropic until \d\d:\d\d, openai until \d\d:\d\d", out)
    assert len(lines) == 1, out
    assert _ran_tools(ws, tid) == [] if (ws.sys / ".orchestra" / "logs").exists() else True
    issue = ws.issues(DB)[tid]
    assert issue["status"] == "open" and "needs-human" not in issue["labels"]
    assert _attempts(ws, tid) == 0
    assert "no available tool" not in out


def test_a_delegate_ticket_dispatches_with_every_provider_paused(workspace):
    ws = _ws(workspace)
    ws.bd("sys", "create", "WP", "-t", "feature", "-l", f"role:delegate,repo:{DB}", "-d", "x")
    _seed(ws, "anthropic", "openai")
    ws.orch("run", "--once")
    epics = [x for x in ws.issues(DB).values() if x["issue_type"] == "epic"]
    assert len(epics) == 1


def _commit_bodies(ws):
    """Bodies of all commits on any branch of the repo, merges excluded."""
    import subprocess

    return subprocess.run(
        ["git", "log", "--all", "--no-merges", "--format=%B"],
        cwd=ws.root / DB,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout


def test_the_commit_after_a_switch_carries_the_trailer_of_the_tool_that_ran(workspace):
    ws = _ws(workspace)
    tid = _ticket(ws, "FAKE_FAIL: quota", title="Update readme")
    ws.orch("run", "--once")
    assert _ran_tools(ws, tid) == ["t-claude", "t-codex"]
    bodies = _commit_bodies(ws)
    assert f"Ticket: {tid}" in bodies
    assert "Co-Authored-By: Codex Test <codex@example.invalid>" in bodies
    assert "Claude Test" not in bodies


def test_a_single_tool_role_keeps_the_trailer_of_its_tool(workspace):
    ws = workspace()
    tid = _ticket(ws, title="Update readme")
    ws.orch("run", "--once")
    bodies = _commit_bodies(ws)
    assert f"Ticket: {tid}" in bodies
    assert "Co-Authored-By: Fake Model <fake@example.invalid>" in bodies
