"""The test-budget doctor repo check (ADR-0029 Decision 8)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beads_orch import doctor
from beads_orch.doctor import Result


@pytest.mark.parametrize(
    ("repo", "journal", "expected"),
    [
        ({}, True, Result("ok", "no test budget")),
        ({"test_budget_e2e_group": "tests/custom"}, True, Result("ok", "no test budget")),
        (
            {"test_budget_s": 30, "integration_branches": True},
            False,
            Result(
                "warn",
                "a test budget is set but [general] journal = false; the budget has no data",
                "set [general] journal = true or remove test_budget_s and test_budget_e2e "
                "from [repos.r]",
            ),
        ),
        (
            {"test_budget_e2e": 5},
            True,
            Result(
                "warn",
                "a test budget is set but integration_branches is not true; "
                "orch measures the budget only at a change merge",
                "set integration_branches = true or remove test_budget_s and "
                "test_budget_e2e from [repos.r]",
            ),
        ),
        (
            {"test_budget_s": 30},
            False,
            Result(
                "warn",
                "a test budget is set but [general] journal = false; the budget has no data; "
                "a test budget is set but integration_branches is not true; "
                "orch measures the budget only at a change merge",
                "set [general] journal = true or remove test_budget_s and test_budget_e2e "
                "from [repos.r]; set integration_branches = true or remove test_budget_s and "
                "test_budget_e2e from [repos.r]",
            ),
        ),
        (
            {"test_budget_s": 30, "integration_branches": True},
            True,
            Result("ok", "test budget 30 s, - e2e tests in tests/e2e"),
        ),
    ],
)
def test_req182_c_doctor_test_budget(repo, journal, expected, tmp_path):
    cfg = SimpleNamespace(repos={"r": repo}, general={"journal": journal})
    ctx = doctor.Context(
        cfg=cfg,
        config_error=None,
        repos=("r",),
        tools=(),
        item="r",
    )
    before = set(tmp_path.iterdir())

    actual = doctor._test_budget(ctx)

    assert actual == [expected]
    assert len(actual) == 1
    assert set(tmp_path.iterdir()) == before


def test_test_budget_follows_gate_target_in_registry():
    checks = {check.name: check for check in doctor._BUILTINS}
    names = [check.name for check in doctor._BUILTINS]
    assert names.index("test-budget") == names.index("gate-target") + 1
    assert checks["test-budget"].scope == "repo"


def test_test_budget_is_not_in_preflight_fail_set(monkeypatch):
    from beads_orch import preflight

    selected = []
    monkeypatch.setattr(preflight, "_run", lambda cfg, only: selected.extend(only) or [])
    preflight.check(object())
    assert selected == ["programs", "gate-shell"]
