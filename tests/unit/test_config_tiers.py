"""Tool tier and capability configuration validation (REQ-454)."""

from __future__ import annotations

import pytest

from beads_orch.platform.config import (
    TIERS,
    Config,
    ConfigError,
    derived_tools,
    listed_tools,
    meets,
    role_tools,
    tool_tier,
)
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


TOOLS = """
[tools.claude-haiku]
tier = "small"
capabilities = ["fast"]
[tools.codex-luna]
tier = "small"
capabilities = ["fast", "local"]
[tools.claude-sonnet]
tier = "standard"
[tools.claude-opus]
tier = "frontier"
[tools.qwen]
"""


def roles(tmp_path, body):
    return load(tmp_path, TOOLS + body)


def test_req455_need_nobody_meets(tmp_path):
    with pytest.raises(ConfigError, match=r"\[roles\.impl-simple\] no tool meets tier small"):
        roles(tmp_path, '[roles.impl-simple]\ntier = "small"\nneeds = ["gpu"]\n')


def test_req455_listed_tool_on_another_tier(tmp_path):
    body = '[roles.impl-simple]\ntier = "small"\ntool = "claude-sonnet"\n'
    with pytest.raises(ConfigError, match=r"\[roles\.impl-simple\].*claude-sonnet"):
        roles(tmp_path, body)


def test_req455_malformed_singular_tool_names_the_role(tmp_path):
    body = '[roles.impl]\ntier = "small"\ntool = ["claude-haiku"]\n'
    with pytest.raises(ConfigError, match=r"\[roles\.impl\] tools names"):
        roles(tmp_path, body)


def test_req455_needs_without_tier(tmp_path):
    with pytest.raises(ConfigError, match=r"\[roles\.rank\] needs requires tier"):
        roles(tmp_path, '[roles.rank]\ntool = "qwen"\nneeds = ["fast"]\n')


@pytest.mark.parametrize("tier", ["2", '"huge"'])
def test_req455_bad_tier_value(tmp_path, tier):
    with pytest.raises(ConfigError, match=r"\[roles\.impl-simple\] tier must be one of"):
        roles(tmp_path, f"[roles.impl-simple]\ntier = {tier}\n")


def test_req455_malformed_needs(tmp_path):
    with pytest.raises(ConfigError, match=r"\[roles\.x\] needs"):
        roles(tmp_path, '[roles.x]\ntier = "small"\nneeds = "fast"\n')


def test_req456_tier_only_list(tmp_path):
    cfg = roles(tmp_path, '[roles.x]\nkind = "work"\ntier = "small"\n')
    assert role_tools(cfg.roles["x"], cfg) == ["claude-haiku", "codex-luna"]
    assert derived_tools(cfg.roles["x"], cfg) == ["claude-haiku", "codex-luna"]


def test_req456_listed_tool_preferred(tmp_path):
    cfg = roles(tmp_path, '[roles.x]\ntier = "small"\ntools = ["codex-luna"]\n')
    rc = cfg.roles["x"]
    assert role_tools(rc, cfg) == ["codex-luna", "claude-haiku"]
    assert listed_tools(rc) == ["codex-luna"]
    assert derived_tools(rc, cfg) == ["claude-haiku"]


def test_req456_needs_filters_by_capabilities(tmp_path):
    cfg = roles(tmp_path, '[roles.x]\ntier = "small"\nneeds = ["local"]\n')
    assert role_tools(cfg.roles["x"], cfg) == ["codex-luna"]


def test_req456_role_without_tier(tmp_path):
    cfg = roles(tmp_path, '[roles.x]\ntools = ["qwen", "claude-opus"]\n')
    assert role_tools(cfg.roles["x"], cfg) == ["qwen", "claude-opus"]


def test_req454_tool_without_tier(tmp_path):
    cfg = roles(tmp_path, '[roles.x]\ntier = "small"\ntools = ["claude-haiku"]\n')
    assert "qwen" not in role_tools(cfg.roles["x"], cfg)
    assert not meets("qwen", cfg.roles["x"], cfg)
    with pytest.raises(ConfigError, match=r"\[roles\.y\].*qwen"):
        roles(tmp_path, '[roles.y]\ntier = "small"\ntools = ["qwen"]\n')


def test_req456_review_role_orders_by_tier(tmp_path):
    body = (
        '[roles.rev]\nkind = "review"\ntier = "standard"\n'
        'tools = ["claude-opus", "claude-sonnet"]\n'
    )
    cfg = roles(tmp_path, body)
    assert role_tools(cfg.roles["rev"], cfg) == ["claude-sonnet", "claude-opus"]
