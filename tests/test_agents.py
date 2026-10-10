"""Prompt rendering: $ORCH is the orch-agent wrapper name, nothing of orch's Python (ADR-0007)."""

from __future__ import annotations

from pathlib import Path

import pytest

import beads_orch
from beads_orch import agents, config
from beads_orch.config import Config

TOML = """
[workspace]
system_repo = "s"
prompts_dir = "p"
[repos.s]
path = "s"
level = "system"
base_branch = "main"
[repos.r]
path = "r"
base_branch = "develop"
[roles]
"""


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    (tmp_path / "orch.toml").write_text(TOML)
    (tmp_path / "p").mkdir()
    c = Config().load(tmp_path / "orch.toml")
    monkeypatch.setattr(agents, "C", c)
    monkeypatch.setattr(config, "C", c)
    return c


def test_orch_cmd_is_the_constant(cfg):
    assert cfg.orch_cmd == "orch-agent"


def test_bundled_worker_prompt_has_no_interpreter_or_venv(cfg, monkeypatch, tmp_path):
    venv = str(tmp_path / "some-venv")
    monkeypatch.setenv("VIRTUAL_ENV", venv)
    import sys

    out = agents.render({"prompt": "worker.md"}, "r", TICKET="r-1")
    assert "orch-agent" in out
    assert sys.executable not in out
    assert "-m beads_orch" not in out
    assert str(Path(beads_orch.__file__).parent) not in out
    assert venv not in out


def test_custom_prompt_from_an_earlier_version_renders_as_orch_agent(cfg):
    (cfg.prompts_dir / "old.md").write_text('$ORCH backlog --from $TICKET --title "x"')
    out = agents.render({"prompt": "old.md"}, "r", TICKET="r-7")
    assert out.startswith('orch-agent backlog --from r-7 --title "x"')
