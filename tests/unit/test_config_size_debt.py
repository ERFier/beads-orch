"""Config.load validation of the size-debt keys (ADR-0169, REQ-730)."""

from __future__ import annotations

import pytest

from beads_orch.platform.config import Config, ConfigError
from tests.unit.test_config import write

WORK = "[roles.impl-complex]\nkind = 'work'\n"


def load(tmp_path, repo=""):
    p = write(tmp_path, repo=repo)
    p.write_text(p.read_text(encoding="utf-8") + WORK, encoding="utf-8")
    return Config().load(p)


def fails(tmp_path, key, repo):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, repo=repo)
    assert f"[repos.sys] {key}" in str(e.value)


@pytest.mark.parametrize("value", ['"../b.toml"', '"/abs.toml"'], ids=["outside", "absolute"])
def test_req730_budget_path_outside_repo(tmp_path, value):
    fails(tmp_path, "size_budget", repo=f"size_budget = {value}\n")


@pytest.mark.parametrize("value", ["-1", "true", '"3"'], ids=["negative", "bool", "string"])
@pytest.mark.parametrize("budget", ['size_budget = "size-budget.toml"\n', ""], ids=["set", "unset"])
def test_req730_target_not_non_negative_integer(tmp_path, value, budget):
    repo = f"{budget}size_debt_target = {value}\n"
    fails(tmp_path, "size_debt_target", repo=repo)


def test_req730_valid_keys_load(tmp_path):
    repo = load(tmp_path, repo='size_budget = "size-budget.toml"\nsize_debt_target = 2\n').repos[
        "sys"
    ]
    assert repo["size_budget"] == "size-budget.toml"
    assert repo["size_debt_target"] == 2


def test_req730_unset_budget_keeps_detector_off(tmp_path):
    assert load(tmp_path).repos["sys"].get("size_budget") is None
