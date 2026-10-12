from __future__ import annotations

import dataclasses

import pytest

from beads_orch import hooks
from beads_orch.strategies import Failure, Generic, Strategy


def test_generic_registered():
    assert isinstance(hooks.STRATEGIES["generic"], Generic)


def test_generic_command():
    g = Generic()
    cmd = ["agent", "-p", "{prompt}", "--x", "--p={prompt}"]
    want = ["agent", "-p", "hi", "--x", "--p=hi"]
    assert g.command(cmd, "hi", "S", False) == want
    assert g.command(cmd, "hi", "S", True) == want


def test_generic_env_and_classify():
    assert Generic().env() == {}
    msg = "You've hit your session limit · resets 4:20pm (Europe/Berlin)"
    assert Generic().classify(msg, "") is None


def test_registration_replaces(monkeypatch):
    monkeypatch.setattr(hooks, "STRATEGIES", dict(hooks.STRATEGIES))

    class Other(Strategy):
        pass

    assert hooks.strategy("generic")(Other) is Other
    assert isinstance(hooks.STRATEGIES["generic"], Other)


def test_failure_frozen():
    f = Failure("quota", "x")
    assert f.until is None
    with pytest.raises(dataclasses.FrozenInstanceError):
        f.cls = "y"


def _cfg(tmp_path, tool_body):
    from beads_orch.config import Config

    p = tmp_path / "orch.toml"
    p.write_text(
        '[workspace]\nsystem_repo = "sys"\n[repos.sys]\npath = "sys"\n[roles]\n'
        f"[tools.t]\n{tool_body}\n",
        encoding="utf-8",
    )
    return Config().load(p)


def test_provider_of(tmp_path, monkeypatch):
    from beads_orch import config, strategies

    class Anth(Strategy):
        name = "claude-code"
        default_provider = "anthropic"

    monkeypatch.setitem(hooks.STRATEGIES, "claude-code", Anth())
    cfg = _cfg(tmp_path, 'cmd = ["agent"]')
    cfg.tools["claude"] = {"cmd": ["claude", "-p"]}
    cfg.tools["qwen"] = {"cmd": ["agent"]}
    cfg.tools["x"] = {"cmd": ["agent"], "provider": "x"}
    monkeypatch.setattr(config, "C", cfg)
    assert strategies.provider_of("claude") == "anthropic"
    assert strategies.provider_of("qwen") == "qwen"
    assert strategies.provider_of("x") == "x"


def test_validate_strategies(tmp_path):
    from beads_orch.config import ConfigError
    from beads_orch.strategies import validate_strategies

    validate_strategies(_cfg(tmp_path, 'cmd = ["agent"]\nagent = "generic"'))
    with pytest.raises(ConfigError, match=r"\[tools\.t\] agent names an unknown strategy 'cursor'"):
        validate_strategies(_cfg(tmp_path, 'cmd = ["agent"]\nagent = "cursor"'))


@pytest.mark.e2e
def test_unknown_strategy_exits_2(workspace):
    import subprocess
    import sys

    ws = workspace()
    p = ws.sys / "orch.toml"
    p.write_text(
        p.read_text(encoding="utf-8").replace("[tools.fake]\n", '[tools.fake]\nagent = "cursor"\n'),
        encoding="utf-8",
    )
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "status"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r.returncode == 2
    assert "[tools.fake] agent names an unknown strategy 'cursor'" in r.stderr


@pytest.mark.e2e
def test_plugin_strategy_is_accepted(workspace):
    ws = workspace(plugin_files=["plugins/s.py"])
    (ws.sys / "plugins").mkdir()
    (ws.sys / "plugins" / "s.py").write_text(
        "from beads_orch import hooks\nfrom beads_orch.strategies import Strategy\n\n\n"
        '@hooks.strategy("my-agent")\nclass My(Strategy):\n    name = "my-agent"\n',
        encoding="utf-8",
    )
    p = ws.sys / "orch.toml"
    p.write_text(
        p.read_text(encoding="utf-8").replace(
            "[tools.fake]\n", '[tools.fake]\nagent = "my-agent"\n'
        ),
        encoding="utf-8",
    )
    ws.orch("status")
