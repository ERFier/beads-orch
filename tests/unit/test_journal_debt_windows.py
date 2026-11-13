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


def _named(ticket, minute, duration=400.0, **extra):
    return _gate(duration, minute) | {"ticket": ticket} | extra


_FULL = [_named(f"t{i}", i) for i in range(5)]
_INTERLEAVED = [
    x for pair in zip(_FULL, [_named("r", 9, rules=["docs"])] * 5, strict=True) for x in pair
]


@pytest.mark.req("REQ-752")
@pytest.mark.parametrize(
    ("lines", "size", "newest"),
    [
        ([], 3, []),
        (_FULL, 3, ["t2", "t3", "t4"]),
        (_INTERLEAVED, 3, ["t2", "t3", "t4"]),
        (
            [
                _named("f1", 0, outcome="failed", rules=["docs"]),
                _named("f2", 1, outcome="failed"),
                _named("t1", 2),
            ],
            3,
            ["t1"],
        ),  # fmt: skip
        (
            [_named("a", 0, rules=True), _named("b", 1, rules="docs"), _named("c", 2)],
            3,
            ["a", "b", "c"],
        ),  # fmt: skip
        (
            [_named(f"old{i}", i) for i in range(10)] + [_named("new", 10, host="b", cpus=6)],
            10,
            ["new"],
        ),  # fmt: skip
    ],
)
def test_req752_debt_window_and_debt_windows_keep_the_known_selection(lines, size, newest):
    # expected tickets are written out by hand, not derived from debt_windows
    assert [x["ticket"] for x in journal.debt_window(lines, "r", None, size)] == newest
    assert [x["ticket"] for x in journal.debt_windows(lines, "r", None, size)[0]] == newest
