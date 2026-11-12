"""Extension points: plugin kinds and hooks, prompt overrides, config discovery."""

from __future__ import annotations

from pathlib import Path

import pytest

from beads_orch.platform.config import Config, find_config
from beads_orch.platform.hooks import on

PLUGIN = """
from pathlib import Path
from beads_orch.adapters.beads.bd import bd_close
from beads_orch.platform.hooks import kind, on

@kind("echo")
def echo(db, issue, role, rc, state):
    Path(rc["marker"]).write_text(issue["title"])
    bd_close(db, issue["id"], "echoed")

@on("merged")
def merged(db, ticket, branch):
    with open(Path(__file__).with_name("merged.log"), "a") as f:
        f.write(f"{db} {ticket['id']} {branch}\\n")
"""


def test_unknown_event_is_rejected():
    with pytest.raises(ValueError):
        on("no-such-event")


def test_workspace_prompt_overrides_bundled_prompt(tmp_path):
    (tmp_path / "orch.toml").write_text(
        '[workspace]\nsystem_repo = "s"\nprompts_dir = "p"\n[repos.s]\npath = "s"\n[roles]\n'
    )
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "worker.md").write_text("custom $TICKET")
    c = Config().load(tmp_path / "orch.toml")
    assert c.prompt_text("worker.md") == "custom $TICKET"
    assert "You are the **tester**" in c.prompt_text("tester.md")


def test_config_is_found_by_upward_search(tmp_path, monkeypatch):
    (tmp_path / "orch.toml").write_text("")
    (tmp_path / "a" / "b").mkdir(parents=True)
    monkeypatch.chdir(tmp_path / "a" / "b")
    assert find_config() == tmp_path / "orch.toml"
    monkeypatch.setenv("ORCH_CONFIG", "/elsewhere/orch.toml")
    assert find_config() == Path("/elsewhere/orch.toml")
    assert find_config("/explicit.toml") == Path("/explicit.toml")


# ---------------------------------------------------------------- changelog fragment


@pytest.mark.parametrize("event", ["provider_paused", "provider_resumed"])
def test_provider_events_register(event):
    on(event)(lambda **kw: None)


def test_extending_gate_backend_example_registers(monkeypatch):
    import re

    from beads_orch.platform import hooks

    text = (Path(__file__).resolve().parents[2] / "docs/extending.md").read_text(encoding="utf-8")
    section = text.split("#### A plugin backend", 1)[1]
    code = re.search(r"```python\n(.*?)```", section, re.S).group(1)
    monkeypatch.setattr(hooks, "GATE_BACKENDS", dict(hooks.GATE_BACKENDS))
    exec(compile(code, "extending-gate-backend", "exec"), {})  # noqa: S102  # the docs example
    backend = hooks.GATE_BACKENDS["fake-local"]
    assert backend.kind == "local"
    assert "shell" in hooks.GATE_BACKENDS
