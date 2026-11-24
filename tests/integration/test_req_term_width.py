"""REQ-lu9q: gates and agents have a stable terminal size."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beads_orch.adapters.strategies import Strategy
from beads_orch.app import agents
from beads_orch.app import gate as gates
from beads_orch.platform.config import C
from beads_orch.platform.hooks import STRATEGIES
from tests.integration.test_req_gate_reuse import _git, _issue

pytestmark = pytest.mark.component("ops")


def test_lu9q_gate_gets_fixed_terminal_size(monkeypatch, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "a").write_text("a\n")
    _git(repo, "add", "a")
    _git(repo, "commit", "-qm", "init")
    seen = tmp_path / "gate-env"
    monkeypatch.setenv("COLUMNS", "50")
    monkeypatch.setenv("LINES", "10")
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {"timeout_s": 60}, raising=False)
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)

    ok, _, _ = gates.run_gate("db", _issue(f'echo "$COLUMNS $LINES" > {seen}'), str(repo))

    assert ok
    assert seen.read_text(encoding="utf-8").strip() == "200 50"


def test_lu9q_agent_gets_fixed_terminal_size(monkeypatch, tmp_path):
    seen = tmp_path / "agent-env"
    script = tmp_path / "agent"
    script.write_text(
        f'#!/bin/sh\necho "$COLUMNS $LINES" > "{seen}"\nprintf \'{{"status":"done"}}\' > "$ORCH_RESULT_FILE"\n',
        encoding="utf-8",
    )
    script.chmod(0o755)
    monkeypatch.setenv("COLUMNS", "50")
    monkeypatch.setenv("LINES", "10")
    monkeypatch.setattr(
        C, "tools", {"tool": {"cmd": [str(script)], "provider": "tool"}}, raising=False
    )
    monkeypatch.setattr(C, "roles", {}, raising=False)
    monkeypatch.setattr(C, "general", {"timeout_s": 60, "journal": False}, raising=False)
    monkeypatch.setattr(C, "repos", {"db": {"require_approval": False}}, raising=False)
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "logs", tmp_path / "logs", raising=False)
    monkeypatch.setattr(C, "path", tmp_path / "orch.toml", raising=False)
    monkeypatch.setattr(C, "tmp_root", tmp_path / "temps", raising=False)
    monkeypatch.setattr(agents, "issue", lambda db, tid: {"id": tid, "labels": []})
    monkeypatch.setattr(agents, "bd_env", lambda db: {})
    monkeypatch.setattr("beads_orch.adapters.agents.install_fingerprint", lambda: "same")
    monkeypatch.setattr("beads_orch.app.agents.install_fingerprint", lambda: "same")
    monkeypatch.setattr("beads_orch.adapters.agents._check_install", lambda *args: None)
    monkeypatch.setattr("beads_orch.app.agents._check_install", lambda *args: None)
    monkeypatch.setattr(agents, "restore_ticket", lambda *args: None)
    monkeypatch.setattr(
        agents, "question_repo", lambda: SimpleNamespace(questions=lambda *a: iter(()))
    )

    class TestStrategy(Strategy):
        name = "test"

        def env(self):
            return {"COLUMNS": "75"}

    strategy = TestStrategy()
    monkeypatch.setitem(STRATEGIES, "test", strategy)
    monkeypatch.setattr(agents, "tool_strategy", lambda tool: "test")
    monkeypatch.setattr("beads_orch.adapters.agents._engine_snapshot", lambda: None)
    monkeypatch.setattr("beads_orch.app.agents._engine_snapshot", lambda: None)
    monkeypatch.setattr("beads_orch.adapters.agents._engine_sweep", lambda *args: [])
    monkeypatch.setattr("beads_orch.app.agents._engine_sweep", lambda *args: [])

    agents.run_agent("db", "tool", "prompt", tmp_path, "ticket")

    assert seen.read_text(encoding="utf-8").strip() == "200 50"
