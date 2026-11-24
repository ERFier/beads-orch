"""Prompt rendering: $ORCH is the orch-agent wrapper name, nothing of orch's Python (ADR-0007)."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.component("runner")


def test_run_agent_start_line_shows_the_family_default(workspace):
    ws = workspace()
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    for tool in ("fake", "qwen"):
        text = text.replace(f"[tools.{tool}]\n", f'[tools.{tool}]\nagent = "claude-code"\n', 1)
    toml.write_text(text, encoding="utf-8")
    tid = ws.bd(
        "csaf-toolkit", "create", "Start", "-t", "task", "-l", "role:impl-simple", "--metadata",
        '{"test": "true"}', "-p", "1",
    )["id"]  # fmt: skip
    out = ws.orch("run", "--max", "1")
    assert f"{tid} (csaf-toolkit): starting qwen [claude] (session " in out
