from __future__ import annotations

import pytest

from tests.unit.test_strategies import _utc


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


@pytest.fixture
def cc(monkeypatch):
    from beads_orch import strategies

    monkeypatch.setattr(strategies, "now_utc", lambda: _utc(2026, 10, 12, 10, 0))
    return strategies.ClaudeCode()
