"""Tool tier and capability configuration validation (REQ-454)."""

from __future__ import annotations

import pytest

from beads_orch.config import TIERS, Config, ConfigError, tool_tier
from tests.unit.test_config import write


def load(tmp_path, tools=""):
    path = write(tmp_path)
    path.write_text(path.read_text(encoding="utf-8") + tools, encoding="utf-8")
    return Config().load(path)


@pytest.mark.parametrize("tier", ["large", 1, [], True])
def test_req454_unknown_tier(tmp_path, tier):
    rendered = (
        f"'{tier}'"
        if isinstance(tier, str)
        else str(tier).lower()
        if isinstance(tier, bool)
        else repr(tier)
    )
    with pytest.raises(ConfigError, match=r"\[tools\.t1\] tier"):
        load(tmp_path, f"[tools.t1]\ntier = {rendered}\n")


def test_req454_malformed_capability(tmp_path):
    with pytest.raises(ConfigError, match=r"\[tools\.t1\] capabilities"):
        load(tmp_path, '[tools.t1]\ncapabilities = ["Read Only"]\n')


@pytest.mark.parametrize(
    "capabilities",
    [
        '["read", "read"]',
        "[" + ", ".join(f'"c{i}"' for i in range(17)) + "]",
        '"read-only"',
        f'["{"a" * 33}"]',
    ],
)
def test_req454_invalid_capabilities(tmp_path, capabilities):
    with pytest.raises(ConfigError, match=r"\[tools\.t1\] capabilities"):
        load(tmp_path, f"[tools.t1]\ncapabilities = {capabilities}\n")


def test_req454_sixteen_distinct_capabilities_and_each_tier_load(tmp_path):
    capabilities = ", ".join(f'"cap-{i}"' for i in range(16))
    for tier in TIERS:
        tier_path = tmp_path / tier
        tier_path.mkdir()
        cfg = load(
            tier_path,
            f'[tools.t1]\ntier = "{tier}"\ncapabilities = [{capabilities}]\n',
        )
        assert cfg.tools["t1"]["tier"] == tier
        assert len(cfg.tools["t1"]["capabilities"]) == 16


def test_tool_tier_returns_value_or_none(tmp_path):
    cfg = load(tmp_path, '[tools.t1]\ntier = "standard"\n[tools.t2]\n')
    assert tool_tier("t1", cfg) == "standard"
    assert tool_tier("t2", cfg) is None
    assert tool_tier("missing", cfg) is None


def test_req454_legacy_tools_are_unchanged(tmp_path):
    cfg = load(tmp_path, '[tools.t1]\ncmd = ["agent"]\n')
    assert cfg.tools == {"t1": {"cmd": ["agent"]}}
