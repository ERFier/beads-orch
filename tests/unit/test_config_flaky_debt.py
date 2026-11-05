"""Config.load validation of the flaky-debt keys (ADR-0113, REQ-556)."""

from __future__ import annotations

import pytest

from beads_orch.config import Config, ConfigError
from tests.unit.test_config import write

WORK = "[roles.impl-complex]\nkind = 'work'\n"


def load(tmp_path, repo="", roles=WORK):
    p = write(tmp_path, repo=repo)
    p.write_text(p.read_text(encoding="utf-8") + roles, encoding="utf-8")
    return Config().load(p)


def fails(tmp_path, key, **kw):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, **kw)
    assert f"[repos.sys] {key}" in str(e.value)


@pytest.mark.parametrize("value", ["0", "true", '"3"'])
def test_req556_invalid_threshold(tmp_path, value):
    fails(tmp_path, "flaky_debt_threshold", repo=f"flaky_debt_threshold = {value}\n")


@pytest.mark.parametrize("value", ["91", "0"])
def test_req556_window_out_of_range(tmp_path, value):
    repo = f"flaky_debt_threshold = 3\nflaky_debt_window_days = {value}\n"
    fails(tmp_path, "flaky_debt_window_days", repo=repo)


@pytest.mark.parametrize(
    "roles", [WORK, "[roles.nobody]\nkind = 'review'\n"], ids=["absent", "other-kind"]
)
def test_req556_unknown_role(tmp_path, roles):
    repo = 'flaky_debt_threshold = 3\nflaky_debt_role = "nobody"\n'
    fails(tmp_path, "flaky_debt_role", repo=repo, roles=roles)


def test_req556_role_not_checked_while_off(tmp_path):
    assert "flaky_debt_threshold" not in load(tmp_path, roles="").repos["sys"]


def test_req556_valid_keys_load(tmp_path):
    repo = load(tmp_path, repo="flaky_debt_threshold = 3\nflaky_debt_window_days = 90\n")
    assert repo.repos["sys"]["flaky_debt_threshold"] == 3
