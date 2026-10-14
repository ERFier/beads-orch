"""End to end: quota, unfinished, protocol and a second provider in one workspace (ADR-0015).

REQ-71 (a quota pause costs no attempt), REQ-78 (unfinished and protocol runs are continued for
free), REQ-82 (a paused provider holds only its own tickets) with the fakes and `claude-code`.
"""

from __future__ import annotations

import json
import re

import pytest

pytestmark = pytest.mark.e2e


def _agent_strategies_ws(workspace):
    ws = workspace()
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    text = text.replace("[tools.fake]\n", '[tools.fake]\nagent = "claude-code"\n', 1)
    text = text.replace("[tools.qwen]\n", '[tools.qwen]\nagent = "generic"\n', 1)
    # reviews run on qwen, so only the work runs need anthropic
    for role in ("review", "review-opus"):
        text = re.sub(rf'(\[roles\.{role}\]\n(?:.*\n)*?tool = )"fake"', r'\1"qwen"', text, count=1)
    text = text.replace(
        'require_approval = true\ntest_command = "true"\nadr_dir',
        'require_approval = false\ntest_command = "true"\nadr_dir',
        1,
    )
    toml.write_text(text, encoding="utf-8")
    return ws


def _ticket(ws, role, title, marker="", prio="2"):
    return ws.bd(
        "csaf-toolkit", "create", title, "-t", "task", "-l", f"role:{role}", "-d",
        f"TEST: true\n{marker}", "-p", prio,
    )["id"]  # fmt: skip


def _state_ticket(ws, db, tid):
    f = ws.sys / ".orchestra" / "state.json"
    if not f.exists():
        return None
    return json.loads(f.read_text(encoding="utf-8")).get("tickets", {}).get(f"{db}:{tid}")


def _paused(ws):
    f = ws.sys / ".orchestra" / "state.json"
    return json.loads(f.read_text(encoding="utf-8")).get("paused", {})


def _attempts(ws, tid):
    return (_state_ticket(ws, "csaf-toolkit", tid) or {}).get("attempts", 0)


def test_quota_unfinished_protocol_and_second_provider_flow(workspace):
    ws = _agent_strategies_ws(workspace)
    quota = _ticket(ws, "impl-complex", "Quota", "FAKE_FAIL: quota", prio="0")
    unfinished = _ticket(ws, "impl-complex", "Unfinished", "FAKE_FAIL: unfinished")
    protocol = _ticket(ws, "impl-complex", "Protocol", "FAKE_FAIL: protocol")
    other = _ticket(ws, "impl-simple", "Second provider")

    out = ws.orch("run", "--once")
    # the quota run paused anthropic; the qwen ticket merged during the pause
    assert f"{quota}: quota anthropic until " in out
    assert "anthropic" in _paused(ws)
    issues = ws.issues("csaf-toolkit")
    assert issues[other]["status"] == "closed", out
    for tid in (quota, unfinished, protocol):
        assert issues[tid]["status"] == "open"
        assert "needs-human" not in issues[tid]["labels"]
        assert _attempts(ws, tid) == 0
    assert f"{unfinished}:" not in out and f"{protocol}:" not in out
    assert "waiting for anthropic until " in out

    status = ws.orch("status")
    assert "Paused providers:" in status
    assert "  anthropic  quota  until " in status

    assert ws.orch("unpause", "anthropic").strip() == "unpaused anthropic"
    assert "Paused providers" not in ws.orch("status")
    out = ws.orch("run", "--once")
    issues = ws.issues("csaf-toolkit")
    for tid in (quota, unfinished, protocol):
        assert issues[tid]["status"] == "closed", out
        assert "needs-human" not in issues[tid]["labels"]
        st = _state_ticket(ws, "csaf-toolkit", tid) or {}
        assert st.get("attempts", 0) == 0
        assert not st.get("history")
    assert f"{unfinished}: unfinished — no result file" in out
    assert "result file invalid" in out
    assert "anthropic" not in _paused(ws)
