"""`orch status` tools block (ADR-0016 Decision 2)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

pytestmark = pytest.mark.component("ops")


def _tools(ws, block):
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    head, _ = text.split("[tools.fake]")
    tail = "\n[roles." + text.split("\n[roles.", 1)[1] if "\n[roles." in text else ""
    toml.write_text(head + block + tail, encoding="utf-8")


def _tools_lines(out):
    lines = out.splitlines()
    i = lines.index("Tools:")
    block = []
    for line in lines[i + 1 :]:
        if not line.startswith("  "):
            break
        block.append(line)
    return block


def test_defaults_show_families_and_no_model(workspace):
    ws = workspace()
    _tools(
        ws,
        '[tools.claude-opus]\ncmd = ["claude", "-p", "{prompt}"]\n'
        '[tools.codex]\ncmd = ["codex", "exec", "{prompt}"]\n\n',
    )
    out = ws.orch("status")
    assert _tools_lines(out) == [
        "  claude-opus  claude-code  anthropic  claude  -",
        "  codex  codex  openai  gpt  -",
    ]


def test_family_model_and_paused_mark(workspace):
    ws = workspace()
    _tools(
        ws,
        '[tools.claude-opus]\ncmd = ["claude", "-p", "{prompt}"]\nmodel = "opus"\n'
        '[tools.codex]\ncmd = ["codex", "exec", "{prompt}"]\nfamily = "o"\n\n',
    )
    state = ws.sys / ".orchestra" / "state.json"
    state.parent.mkdir(exist_ok=True)
    entry = {
        "until": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        "cls": "quota",
        "detail": "limit reached",
        "step": 0,
        "notified": True,
    }
    state.write_text(json.dumps({"paused": {"anthropic": entry}}), encoding="utf-8")
    out = ws.orch("status")
    assert _tools_lines(out) == [
        "  claude-opus  claude-code  anthropic  claude  opus  paused",
        "  codex  codex  openai  o  -",
    ]
    assert out.index("Tools:") < out.index("Paused providers:")


def test_no_tools_no_block(workspace):
    ws = workspace()
    _tools(ws, "")
    assert "Tools:" not in ws.orch("status")
