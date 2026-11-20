"""The gate-debt and test-budget features are registered by the module that implements them."""

from __future__ import annotations

import re
from pathlib import Path

from beads_orch.platform import hooks

DEBT_MODULE = "beads_orch.app.debt"
SRC = Path(__file__).resolve().parents[2] / "src" / "beads_orch"
REGISTRATION = re.compile(r"Feature\(\s*\"(gate-debt|test-budget)\"")


def _feature(name: str) -> hooks.Feature:
    hooks.builtin_features()
    found = [f for f in hooks.FEATURES if f.name == name]
    assert len(found) == 1, name
    return found[0]


def test_gate_debt_and_test_budget_are_registered_by_app_debt() -> None:
    hooks.builtin_features()
    for name in ("gate-debt", "test-budget"):
        assert hooks._FEATURE_MODULES[name] == DEBT_MODULE, name


def test_gate_debt_tunes_gate_trend_pct_and_has_the_new_summary() -> None:
    gate_debt = _feature("gate-debt")
    assert "repos.*.gate_trend_pct" in gate_debt.tunes
    assert gate_debt.summary == (
        "a gate slower than its target, or rising fast, files one candidate to speed it up"
    )


def test_no_other_module_registers_gate_debt_or_test_budget() -> None:
    registrations = {
        path.relative_to(SRC).as_posix(): sorted(set(REGISTRATION.findall(path.read_text())))
        for path in SRC.rglob("*.py")
    }
    found = {rel: names for rel, names in registrations.items() if names}
    assert found == {"app/debt.py": ["gate-debt", "test-budget"]}
