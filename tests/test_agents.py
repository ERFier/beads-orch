"""Prompt rendering: $ORCH is the orch-agent wrapper name, nothing of orch's Python (ADR-0007)."""

from __future__ import annotations

import pytest

from beads_orch import agents, config
from beads_orch.config import Config
from tests.unit.test_agents import TOML, _repo


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    (tmp_path / "orch.toml").write_text(TOML)
    (tmp_path / "p").mkdir()
    c = Config().load(tmp_path / "orch.toml")
    monkeypatch.setattr(agents, "C", c)
    monkeypatch.setattr(config, "C", c)
    return c


# --- result_path and $RESULT_PATH (ADR-0017) -------------------------------------------------


# --- worktree_changed (REQ-73) -------------------------------------------------------------


def test_worktree_changed_untracked_and_clean(tmp_path):
    repo = _repo(tmp_path / "repo")
    assert agents.worktree_changed(repo) is False
    (repo / "f.txt").write_text("x")
    assert agents.worktree_changed(repo) is True


def test_worktree_changed_subdir_and_plain_dir_are_not_changed(tmp_path):
    repo = _repo(tmp_path / "repo")
    (repo / "sub").mkdir()
    (repo / "sub" / "f.txt").write_text("x")
    assert agents.worktree_changed(repo / "sub") is False
    plain = tmp_path / "plain"
    plain.mkdir()
    assert agents.worktree_changed(plain) is False


@pytest.mark.e2e
def test_run_agent_start_line_shows_the_family_default(workspace):
    ws = workspace()
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    for tool in ("fake", "qwen"):
        text = text.replace(f"[tools.{tool}]\n", f'[tools.{tool}]\nagent = "claude-code"\n', 1)
    toml.write_text(text, encoding="utf-8")
    tid = ws.bd(
        "csaf-toolkit", "create", "Start", "-t", "task", "-l", "role:impl-simple", "-d",
        "TEST: true", "-p", "1",
    )["id"]  # fmt: skip
    out = ws.orch("run", "--max", "1")
    assert f"{tid} (csaf-toolkit): starting qwen [claude] (session " in out
