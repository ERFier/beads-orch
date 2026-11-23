"""Validation of configured path gate rules (REQ-324)."""

from __future__ import annotations

import json

import pytest

from beads_orch.platform.config import GATE_STAGES, Config, ConfigError, glob_problem
from tests.unit.test_config import write


def rule(*, omit="", **changes):
    fields = {"name": "docs", "paths": ["docs/**"], "command": "check-docs", **changes}
    return (
        "{ "
        + ", ".join(f"{key} = {json.dumps(value)}" for key, value in fields.items() if key != omit)
        + " }"
    )


@pytest.mark.parametrize(
    ("value", "key", "reason"),
    [
        ('"bad"', "gate_rules", "list of tables"),
        ('["bad"]', "gate_rules", "list of tables"),
        *[(f"[{rule(omit=key)}]", key, "") for key in ("name", "paths", "command")],
        *[
            (f"[{rule(**{key: value})}]", key, "")
            for key, value in (
                ("name", ""),
                ("name", 1),
                ("paths", []),
                ("paths", "docs/**"),
                ("paths", [1]),
                ("command", ""),
                ("command", 1),
                ("name", "Docs"),
                ("name", "a" * 33),
                ("stages", []),
                ("stages", ["release"]),
                ("stages", ["base", "base"]),
                ("stages", "base"),
                ("stages", [1]),
                ("when", "always"),
            )
        ],
        (f"[{rule()}, {rule()}]", "name", "unique"),
        *[
            (f"[{rule(paths=[pattern])}]", "paths", reason)
            for pattern, reason in (
                ("", "empty"),
                ("/docs/**", "starts with /"),
                ("docs\\a", "contains \\"),
                ("docs//a", "empty segment"),
                ("docs/", "empty segment"),
                ("./docs", ". or .. segment"),
                ("../x/**", ". or .. segment"),
                ("a**", "** inside a segment"),
            )
        ],
    ],
)
def test_req324_rejects(tmp_path, value, key, reason):
    path = write(tmp_path, repo=f"gate_rules = {value}")
    with pytest.raises(ConfigError) as exc:
        Config().load(path)
    message = str(exc.value)
    assert message.startswith("orch.toml: [repos.sys] gate_rules")
    assert key in message
    assert reason in message
    assert "got " in message
    if key != "gate_rules":
        index = 1 if reason == "unique" else 0
        assert message.startswith(f"orch.toml: [repos.sys] gate_rules[{index}] {key} ")


@pytest.mark.parametrize("light", ["yes", 1, 0, None])
def test_gate_rules_light_must_be_a_boolean(light):
    from beads_orch.platform.config import _check_gate_rules

    repos = {
        "sys": {
            "gate_rules": [{"name": "docs", "paths": ["docs/**"], "command": "x", "light": light}]
        }
    }
    with pytest.raises(ConfigError) as exc:
        _check_gate_rules(repos)
    message = str(exc.value)
    assert message == (
        f"orch.toml: [repos.sys] gate_rules[0] light must be a boolean, got {light!r}"
    )


@pytest.mark.parametrize("light", [True, False])
def test_gate_rules_light_bool_is_accepted(tmp_path, light):
    path = write(tmp_path, repo=f"gate_rules = [{rule(light=light)}]")
    cfg = Config().load(path)
    assert cfg.repos["sys"]["gate_rules"][0]["light"] is light


@pytest.mark.parametrize("pattern", ["docs/**", "**", "*.md", "docs/[ab]*.md"])
def test_req324_accepts(tmp_path, pattern):
    path = write(tmp_path, repo=f"gate_rules = [{rule(paths=[pattern])}]")
    cfg = Config().load(path)
    assert glob_problem(pattern) is None
    assert cfg.repos["sys"]["gate_rules"] == [
        {"name": "docs", "paths": [pattern], "command": "check-docs"}
    ]
    assert cfg.repos["sys"]["gate_rules"][0].get("stages", GATE_STAGES) == (
        "attempt",
        "integration",
        "base",
    )
