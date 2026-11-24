"""Prompt budget end to end (REQ-526, REQ-528, REQ-529): fake bd, fake agent, no model."""

from __future__ import annotations

import json
import re

import pytest

from tests.e2e.test_req_tool_selection import _hook, _prompt, _starts

pytestmark = pytest.mark.component("telemetry")

DB = "csaf-toolkit"
ROLE = "impl-simple"


def _ws(workspace, context_tokens=None):
    ws = workspace()
    if context_tokens is not None:
        toml = ws.sys / "orch.toml"
        text = toml.read_text(encoding="utf-8")
        assert "[tools.qwen]\n" in text
        toml.write_text(
            text.replace("[tools.qwen]\n", f"[tools.qwen]\ncontext_tokens = {context_tokens}\n", 1),
            encoding="utf-8",
        )
    return ws


def _state(ws):
    return json.loads((ws.sys / ".orchestra" / "state.json").read_text(encoding="utf-8"))


def test_req528_core_over_every_budget_refuses_without_starting_the_agent(workspace, tmp_path):
    """REQ-528: description of 8 KB, budget 3200 bytes: needs-human, no start, no attempt."""
    hook, log = _hook(tmp_path)
    ws = _ws(workspace, context_tokens=8000)  # share 10 -> 800 tokens = 3200 bytes
    desc = f"FAKE_HOOK: {hook}\n" + "\n".join(f"line {i:04d} " + "x" * 70 for i in range(100))
    assert len(desc) > 7000
    tid = ws.bd(
        DB, "create", "Huge", "-t", "task", "-l", f"role:{ROLE}", "--metadata",
        '{"test": "true"}', "-d", desc, "-p", "1",
    )["id"]  # fmt: skip
    out = ws.orch("run", "--once")
    assert _starts(log) == [], out
    issue = ws.issues(DB)[tid]
    assert "needs-human" in issue["labels"], out
    text = out
    m = re.search(
        r"ticket context ([\d.]+) KiB over the budget 3\.1 KiB of tool qwen; split or compact the ticket",
        text,
    )
    assert m, text
    assert float(m.group(1)) >= 8
    assert "environment/tool failure" not in text
    st = _state(ws)
    assert st["tickets"].get(f"{DB}:{tid}", {}).get("attempts", 0) == 0
    assert not st.get("paused")
    assert not list((ws.sys / ".orchestra" / "logs").glob(f"{DB}__{tid}__*"))


def test_req526_oversized_notes_are_cut_and_the_agent_starts(workspace, tmp_path):
    """REQ-526: notes of 230 KB, short description, default budget: marker, prompt < 51200 bytes."""
    hook, log = _hook(tmp_path)
    ws = _ws(workspace)
    tid = ws.bd(
        DB, "create", "Noted", "-t", "task", "-l", f"role:{ROLE}", "--metadata",
        '{"test": "true"}',
        "-d",
        f"FAKE_HOOK: {hook}", "-p", "1",
    )["id"]  # fmt: skip
    entries = [f"entry-{i:03d} " + "n" * 2400 for i in range(95)]
    assert sum(len(e) + 1 for e in entries) > 225_000
    for i in range(0, len(entries), 5):  # one argv is limited to 128 KiB
        ws.bd(DB, "update", tid, "--append-notes", "\n".join(entries[i : i + 5]))
    out = ws.orch("run", "--once")
    starts = _starts(log)
    assert starts, out
    prompt = _prompt(starts[0]["argv"])
    assert len(prompt.encode()) < 51_200
    assert "## Ticket notes\n[cut by orch: ticket-notes" in prompt
    assert f"full text: bd show {tid}]" in prompt
    assert "entry-094" in prompt and "entry-000" not in prompt
