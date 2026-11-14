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


_GOOD = [_named(f"g{i}", i, duration=100.0 + i) for i in range(6)]
_BAD = {
    "text_duration": {"duration_s": "5"},
    "null_duration": {"duration_s": None},
    "bool_duration": {"duration_s": True},
    "nan_duration": {"duration_s": float("nan")},
    "inf_duration": {"duration_s": float("inf")},
    "negative_duration": {"duration_s": -1.0},
    "unparsable_start": {"start": "yesterday"},
    "missing_start": {"start": None},
    "stage_attempt": {"stage": "attempt", "scope": "attempt"},
    "scope_integration": {"scope": "integration"},
    "rule_gate": {"rules": ["docs"]},
    "malformed_profile": {"nice": 99},
    "bad_host": {"host": "a b"},
}


def _tickets(window):
    return [x["ticket"] for x in window]


@pytest.mark.req("REQ-752")
@pytest.mark.parametrize("where", ["inside_newest", "between", "inside_previous", "edges"])
@pytest.mark.parametrize("field", sorted(_BAD))
def test_req752_malformed_lines_never_shift_either_window(field, where):
    bad = _named("bad", 30, 5.0) | _BAD[field]
    # a malformed profile as the very last line is the newest gate: no window (own test below)
    tail = [] if field in ("malformed_profile", "bad_host") else [6]
    slots = {"inside_newest": [4], "between": [3], "inside_previous": [1], "edges": [0, *tail]}
    lines = list(_GOOD)
    for offset, at in enumerate(slots[where]):
        lines.insert(at + offset, dict(bad))
    newest, previous = journal.debt_windows(lines, "r", None, 3)
    assert _tickets(newest) == ["g3", "g4", "g5"]
    assert _tickets(previous) == ["g0", "g1", "g2"]


@pytest.mark.req("REQ-752")
def test_req752_malformed_newest_profile_gives_no_window():
    lines = [*_GOOD, _named("odd", 9) | {"nice": 99}]
    assert journal.debt_windows(lines, "r", None, 3) == ([], [])


@pytest.mark.req("REQ-752")
def test_req752_gates_at_or_before_after_count_in_neither_window():
    older = [_named(f"o{i}", i) for i in range(2)]
    newer = [_named(f"n{i}", 3 + i) for i in range(6)]  # minutes 3..8
    exact = _named("exact", 2)  # start == after exactly
    after = datetime.fromisoformat("2026-10-20T01:02:00+00:00")
    newest, previous = journal.debt_windows([*older, exact, *newer], "r", after, 3)
    assert _tickets(newest) == ["n3", "n4", "n5"]
    assert _tickets(previous) == ["n0", "n1", "n2"]
    # one fewer newer gate: the old ones must not fill the previous window
    newest, previous = journal.debt_windows([*older, exact, *newer[1:]], "r", after, 3)
    assert _tickets(newest) == ["n3", "n4", "n5"]
    assert previous == []


_PROFILED = [
    _named(f"p{i}", i, duration=100.0 + i) | {"host": "build", "gate_workers": 4, "nice": 10}
    for i in range(6)
]


@pytest.mark.req("REQ-752")
@pytest.mark.parametrize("where", ["inside_newest", "between", "inside_previous", "start"])
@pytest.mark.parametrize("missing", ["host", "gate_workers", "nice"])
def test_req752_incomplete_profile_rows_stay_out_of_an_explicit_profile_window(missing, where):
    incomplete = dict(_named("odd", 30, 5.0) | {"host": "build", "gate_workers": 4, "nice": 10})
    del incomplete[missing]
    at = {"inside_newest": 4, "between": 3, "inside_previous": 1, "start": 0}[where]
    lines = list(_PROFILED)
    lines.insert(at, incomplete)
    newest, previous = journal.debt_windows(lines, "r", None, 3)
    assert _tickets(newest) == ["p3", "p4", "p5"]
    assert _tickets(previous) == ["p0", "p1", "p2"]
