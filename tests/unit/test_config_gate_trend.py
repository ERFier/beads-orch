"""Config.load and doctor checks of the gate_trend_pct repo key (debt-gate-test-migration 2.2)."""

from __future__ import annotations

import pytest

from beads_orch.app import debt, doctor
from beads_orch.platform.config import Config, ConfigError
from tests.unit.test_config import write

WORK = "[roles.test]\nkind = 'work'\n"


def load(tmp_path, repo=""):
    p = write(tmp_path, repo=repo)
    p.write_text(p.read_text(encoding="utf-8") + WORK, encoding="utf-8")
    return Config().load(p)


@pytest.mark.parametrize(
    ("value", "got"), [("0", "0"), ("1001", "1001"), ('"25"', "'25'"), ("true", "True")]
)
def test_invalid_trend_fails_load_naming_repo_and_key(tmp_path, value, got):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, repo=f"gate_trend_pct = {value}\n")
    assert str(e.value) == (
        f"orch.toml: [repos.sys] gate_trend_pct must be an integer from 1 to 1000, got {got}"
    )


@pytest.mark.parametrize("value", ["1", "1000"])
def test_trend_bounds_load(tmp_path, value):
    cfg = load(tmp_path, repo=f"gate_trend_pct = {value}\n")
    assert cfg.repos["sys"]["gate_trend_pct"] == int(value)


def test_trend_without_target_loads_warns_and_files_no_debt(tmp_path):
    cfg = load(tmp_path, repo="gate_trend_pct = 25\n")
    ctx = doctor.Context(cfg=cfg, config_error=None, repos=("sys",), tools=(), item="sys")
    [result] = doctor._gate_target(ctx)
    assert result.status == "warn"
    assert result.message == "gate_trend_pct has no effect without gate_target_s"
    assert debt._gate_debt_applies(cfg, "sys") is False
