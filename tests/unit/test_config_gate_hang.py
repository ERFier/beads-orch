"""Gate hang keys `[general] gate_hang_idle_s` and `gate_hang_factor` (REQ-538)."""

from __future__ import annotations

import os

import pytest

from beads_orch.app.cli import main
from beads_orch.platform import config as config_mod
from beads_orch.platform.config import Config, ConfigError
from tests.unit.test_config import write


@pytest.fixture(autouse=True)
def isolated_layers(tmp_path, monkeypatch):
    # keep the user and machine files of the developer's machine out of these tests
    monkeypatch.setenv("ORCH_USER_CONFIG", str(tmp_path / "no-user.toml"))
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(tmp_path / "no-machine.toml"))


@pytest.fixture
def fresh_config(monkeypatch):
    """Swap the process-wide config singleton for a new one; `main` loads into it."""
    fresh = Config()
    monkeypatch.setattr("beads_orch.app.cli.main.C", fresh)
    monkeypatch.setattr("beads_orch.app.cli.parser.C", fresh)
    monkeypatch.setattr("beads_orch.app.cli.checks.C", fresh)
    monkeypatch.setattr("beads_orch.app.cli.show.C", fresh)
    monkeypatch.setattr("beads_orch.app.cli.pipeline.C", fresh)
    monkeypatch.setattr("beads_orch.app.cli.candidates.C", fresh)
    monkeypatch.setattr("beads_orch.app.cli.control.C", fresh)
    monkeypatch.setattr("beads_orch.app.cli.metrics.C", fresh)
    monkeypatch.setattr("beads_orch.app.cli.status.C", fresh)
    monkeypatch.setattr("beads_orch.app.cli.approve.C", fresh)
    monkeypatch.setattr("beads_orch.app.cli.questions.C", fresh)
    monkeypatch.setattr("beads_orch.app.cli.work.C", fresh)
    monkeypatch.setattr("beads_orch.app.cli.setup.C", fresh)
    monkeypatch.setattr("beads_orch.app.cli.agent.C", fresh)
    monkeypatch.setattr(config_mod, "C", fresh)
    return fresh


def test_req538_defaults(tmp_path, capsys, fresh_config):
    p = write(tmp_path)
    cfg = Config().load(p)
    assert (cfg.gate_hang_idle_s, cfg.gate_hang_factor) == (600, 2)
    main.main(["--config", str(p), "config", "show"])
    out = capsys.readouterr().out
    assert "general.gate_hang_idle_s" in out
    assert "general.gate_hang_factor" in out


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("gate_hang_idle_s", "30"),
        ("gate_hang_idle_s", "59"),
        ("gate_hang_idle_s", "86401"),
        ("gate_hang_idle_s", "true"),
        ("gate_hang_idle_s", '"600"'),
        ("gate_hang_factor", "0.5"),
        ("gate_hang_factor", "101"),
        # a valid TOML integer too large for a float must be a ConfigError, not an OverflowError
        ("gate_hang_factor", "1" + "0" * 400),
    ],
)
def test_req538_stretch_out_of_range(tmp_path, capsys, fresh_config, key, value):
    p = write(tmp_path, f"[general]\n{key} = {value}")
    with pytest.raises(ConfigError, match=key):
        Config().load(p)
    # a command that loads the config exits 2 and names the key
    with pytest.raises(SystemExit) as exc:
        main.main(["--config", str(p), "config", "show"])
    assert exc.value.code == 2
    assert key in capsys.readouterr().err


def test_req538_factor_out_of_range_on_reload(tmp_path, capsys):
    p = write(tmp_path, "[general]\ngate_hang_factor = 3")
    cfg = Config().load(p)
    old = os.stat(p).st_mtime_ns
    write(tmp_path, "[general]\ngate_hang_factor = 0.5")
    os.utime(p, ns=(old + 10**9, old + 10**9))
    cfg.reload_if_changed()
    assert cfg.gate_hang_factor == 3
    out = capsys.readouterr().out
    assert "config reload failed" in out
    assert "gate_hang_factor" in out


def test_req538_machine_layer(tmp_path):
    # the machine file is where ORCH_MACHINE_CONFIG (set by the autouse fixture) points
    (tmp_path / "no-machine.toml").write_text("[general]\ngate_hang_idle_s = 1200\n")
    cfg = Config().load(write(tmp_path))
    assert cfg.gate_hang_idle_s == 1200
    assert cfg.gate_hang_factor == 2


@pytest.mark.parametrize(
    ("general", "idle", "factor"),
    [
        ("gate_hang_idle_s = 0", 0, 2),
        ("gate_hang_idle_s = 60", 60, 2),
        ("gate_hang_idle_s = 86400", 86400, 2),
        ("gate_hang_factor = 1", 600, 1),
        ("gate_hang_factor = 1.5", 600, 1.5),
        ("gate_hang_factor = 100", 600, 100),
    ],
)
def test_req538_bounds_accepted(tmp_path, general, idle, factor):
    cfg = Config().load(write(tmp_path, f"[general]\n{general}"))
    assert (cfg.gate_hang_idle_s, cfg.gate_hang_factor) == (idle, factor)
