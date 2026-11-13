"""journal.budget_pick is public and no module still names the private `_budget_pick` (ADR-0029);
journal.debt_windows returns the newest debt window and the previous one (REQ-752)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from beads_orch.platform import journal

_PRIVATE = "_budget_pick"
_ROOT = Path(__file__).resolve().parents[2]
_THIS = Path(__file__).resolve()


def test_budget_pick_is_public_and_no_module_names_the_private_name() -> None:
    assert callable(journal.budget_pick)
    assert not hasattr(journal, _PRIVATE)
    offenders = [
        str(path.relative_to(_ROOT))
        for top in ("src", "tests")
        for path in sorted((_ROOT / top).rglob("*.py"))
        if path.resolve() != _THIS and _PRIVATE in path.read_text(encoding="utf-8")
    ]
    assert offenders == []


def _gate(duration: float, minute: int = 0, workers: int | None = None, **extra: object) -> dict:
    line = {
        "type": "gate",
        "repo": "r",
        "stage": "merge",
        "scope": "full",
        "outcome": "passed",
        "duration_s": duration,
        "start": f"2026-10-20T01:{minute:02d}:00+00:00",
    }
    if workers is not None:
        line["gate_workers"] = workers
    return line | extra


_AFTER = datetime.fromisoformat("2026-10-20T01:02:30+00:00")


@pytest.mark.req("REQ-752")
def test_req752_rise_below_the_target_windows():
    gates = [_gate(d, i) for i, d in enumerate([440, 460, 470, 600, 700, 740])]
    newest, previous = journal.debt_windows(gates, "r", None, 3)
    assert [g["duration_s"] for g in newest] == [600, 700, 740]
    assert [g["duration_s"] for g in previous] == [440, 460, 470]


@pytest.mark.req("REQ-752")
def test_req752_too_few_gates_for_two_windows():
    gates = [_gate(d, i) for i, d in enumerate([440, 460, 600, 700, 740])]
    newest, previous = journal.debt_windows(gates, "r", None, 3)
    assert newest == gates[2:]
    assert previous == []


@pytest.mark.req("REQ-752")
def test_req752_previous_window_of_another_profile():
    other = [_gate(440, i, workers=2) for i in range(3)]
    window = [_gate(600, i + 3, workers=6) for i in range(3)]
    newest, previous = journal.debt_windows([*other, *window], "r", None, 3)
    assert newest == window
    assert previous == []


@pytest.mark.req("REQ-752")
def test_req752_after_filter_applies_to_both_windows():
    gates = [_gate(d, i) for i, d in enumerate([440, 460, 470, 600, 700])]
    newest, previous = journal.debt_windows(gates, "r", _AFTER, 2)
    assert newest == gates[3:]
    assert previous == []
    newest, previous = journal.debt_windows(gates, "r", None, 2)
    assert newest == gates[3:]
    assert previous == gates[1:3]


@pytest.mark.req("REQ-752")
@pytest.mark.parametrize(
    "lines",
    [
        [],
        [_gate(400.0, i) for i in range(5)],
        [_gate(400.0, i) for i in range(5)] + [_gate(20.0, 9, rules=["docs"])],
        [_gate(400.0, 0), _gate(20.0, 1, outcome="failed"), _gate(500.0, 2, workers=3)],
    ],
)
def test_req752_debt_window_is_the_newest_of_debt_windows(lines):
    newest, _previous = journal.debt_windows(lines, "r", None, 3)
    assert journal.debt_window(lines, "r", None, 3) == newest
