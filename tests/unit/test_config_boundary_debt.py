"""Config.load validation of the boundary-debt keys (ADR-0170, REQ-736)."""

from __future__ import annotations

import pytest

from beads_orch.platform import confkeys, hooks
from beads_orch.platform.config import Config, ConfigError
from tests.unit.test_config import write


def load(tmp_path, repo=""):
    return Config().load(write(tmp_path, repo=repo))


def fails(tmp_path, key, repo):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, repo=repo)
    assert f"[repos.sys] {key}" in str(e.value)


@pytest.mark.parametrize(
    "value",
    [
        '"../b.toml"',
        '"/abs.toml"',
        '"a/../b.toml"',
        '""',
        "3",
        "true",
        '"a\\\\b.toml"',
        '"a\\u0000b.toml"',
        '["a.toml"]',
        "[]",
        "1.5",
    ],
    ids=[
        "outside",
        "absolute",
        "embedded-dotdot",
        "empty",
        "int",
        "bool",
        "backslash",
        "nul",
        "list",
        "empty-list",
        "float",
    ],
)
def test_req736_budget_path_outside_repo(tmp_path, value):
    fails(tmp_path, "boundary_budget", repo=f"boundary_budget = {value}\n")


@pytest.mark.parametrize(
    "budget", ['boundary_budget = "boundary-budget.toml"\n', ""], ids=["set", "unset"]
)
@pytest.mark.parametrize(
    "value", ["-1", "true", '"3"', "1.0"], ids=["negative", "bool", "string", "float"]
)
def test_req736_negative_target(tmp_path, value, budget):
    repo = f"{budget}boundary_debt_target = {value}\n"
    fails(tmp_path, "boundary_debt_target", repo=repo)


def test_req736_valid_keys_load(tmp_path):
    repo = 'boundary_budget = "boundary-budget.toml"\nboundary_debt_target = 2\n'
    loaded = load(tmp_path, repo=repo).repos["sys"]
    assert loaded["boundary_budget"] == "boundary-budget.toml"
    assert loaded["boundary_debt_target"] == 2


def test_req736_target_huge_int_accepted(tmp_path):
    huge = 2**62
    loaded = load(tmp_path, repo=f"boundary_debt_target = {huge}\n").repos["sys"]
    assert loaded["boundary_debt_target"] == huge


def test_req736_unset_budget_keeps_detector_off(tmp_path):
    assert load(tmp_path).repos["sys"].get("boundary_budget") is None


def test_req736_feature_is_registered_opt_in():
    feature = {f.name: f for f in hooks.builtin_features()}["boundary-debt"]
    assert feature.default_on is False
    assert feature.keys == ("repos.*.boundary_budget",)
    assert feature.tunes == ("repos.*.boundary_debt_target",)


def test_req736_target_default_is_zero():
    assert confkeys.default("repos.*.boundary_debt_target") == 0
