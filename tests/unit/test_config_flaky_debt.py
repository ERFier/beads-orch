"""Config.load validation of the flaky-debt keys (ADR-0113, REQ-556)."""

from __future__ import annotations

import pytest

from beads_orch.app import doctor
from beads_orch.app.doctor import Context, Result
from beads_orch.platform.config import Config, ConfigError
from tests.unit.test_config import write
from tests.unit.test_doctor_registry import _cfg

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


def _ctx(repo, general):
    return Context(
        cfg=_cfg(repos={"r": repo}, general=general),
        config_error=None,
        repos=("r",),
        tools=(),
        item="r",
    )


@pytest.mark.parametrize(
    ("repo", "general"),
    [
        ({"flaky_debt_threshold": 3, "gate_rerun": "pytest"}, {"journal": False}),
        ({"flaky_debt_threshold": 3, "gate_rerun": ""}, {"journal": True}),
        ({"flaky_debt_threshold": 3}, {}),
    ],
)
def test_req556_no_data(repo, general):
    [result] = doctor._flaky_debt(_ctx(repo, general))
    assert result.status == "warn"
    assert "no data" in result.message
    assert result.hint


def test_req556_data_present_and_off():
    repo = {"flaky_debt_threshold": 3, "gate_rerun": "pytest", "flaky_debt_window_days": 14}
    assert doctor._flaky_debt(_ctx(repo, {"journal": True})) == [
        Result("ok", "flaky-debt threshold 3 over 14 days")
    ]
    assert doctor._flaky_debt(_ctx({}, {"journal": False})) == [
        Result("ok", "no flaky-debt threshold")
    ]


def test_req556_check_registered_after_test_budget():
    names = [c.name for c in doctor._BUILTINS]
    check = doctor._BUILTINS[names.index("flaky-debt")]
    assert names.index("flaky-debt") == names.index("test-budget") + 1
    assert check.scope == "repo"
    assert check.fn is doctor._flaky_debt
    assert check.doc
