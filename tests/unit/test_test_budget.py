"""Journal test budgets and the doctor repo check (ADR-0029 Decisions 5 and 8)."""

from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace

import pytest

from beads_orch import doctor, journal
from beads_orch.doctor import Result

_REF_START = "2026-10-20T10:00:00+00:00"
_GATE_START = "2026-10-20T12:00:00+00:00"
_RESULT = {
    "gate_s": 460.0,
    "added_s": 60.0,
    "noise_s": None,
    "est_s": 9.2,
    "added_tests": 100,
    "added_e2e": 20,
    "gate_ticket": "change",
    "gate_start": _GATE_START,
    "ref_ticket": "other",
    "ref_start": _REF_START,
}
_NO_COUNTS = _RESULT | {"est_s": None, "added_tests": None, "added_e2e": None}


def _budget_line(ticket="change", **fields):
    reference = ticket == "other"
    return {
        "type": "gate",
        "repo": "r",
        "ticket": ticket,
        "stage": "merge",
        "outcome": "passed",
        "start": _REF_START if reference else _GATE_START,
        "duration_s": 400 if reference else 460,
        "tests": {
            "count": 4000 if reference else 4100,
            "groups": [["tests/e2e", 100.0 if reference else 120.0, 980 if reference else 1000]],
        },
    } | fields


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        pytest.param(
            [_budget_line("other"), _budget_line(scope="full")], _RESULT, id="spec-example"
        ),
        pytest.param(
            [{k: v for k, v in _budget_line("other").items() if k != "tests"}, _budget_line()],
            _NO_COUNTS,
            id="reference-without-summary",
        ),
        pytest.param([_budget_line()], None, id="no-reference"),
        pytest.param([_budget_line("other")], None, id="no-change-gate"),
        pytest.param([], None, id="empty-journal"),
        pytest.param(
            [_budget_line("other"), _budget_line(tests={"count": 4100, "groups": []})],
            _RESULT | {"est_s": None, "added_e2e": -980},
            id="missing-gate-group",
        ),
        pytest.param(
            [_budget_line("other", tests={"count": 4000}), _budget_line()],
            _RESULT | {"est_s": 460.0, "added_e2e": 1000},
            id="missing-reference-group",
        ),
        pytest.param(
            [
                _budget_line("other"),
                _budget_line(start="2026-10-20T11:00:00+00:00", duration_s=440),
                _budget_line("late", start="2026-10-20T11:30:00+00:00"),
                _budget_line("equal", start="2026-10-20T11:00:00+00:00"),
                _budget_line(),
            ],
            _RESULT,
            id="reference-precedes-first-change-gate-strictly",
        ),
        pytest.param(
            [
                _budget_line("other"),
                _budget_line("change.1", start="2026-10-20T11:00:00+00:00"),
                _budget_line(),
            ],
            _RESULT,
            id="all-change-tickets-excluded-as-reference",
        ),
        pytest.param(
            [_budget_line(), _budget_line("other"), _budget_line(start=_REF_START)],
            _RESULT | {"gate_start": _REF_START},
            id="first-and-last-change-gates-in-file-order",
        ),
        pytest.param(
            [
                _budget_line("other"),
                _budget_line(),
                _budget_line("older", start="2026-10-20T09:00:00+00:00", duration_s=300),
            ],
            _RESULT
            | {
                "ref_ticket": "older",
                "ref_start": "2026-10-20T09:00:00+00:00",
                "added_s": 160.0,
                "added_tests": 0,
                "added_e2e": 0,
                "est_s": 0.0,
            },
            id="reference-in-file-order-even-after-gate",
        ),
        pytest.param(
            [
                _budget_line("other"),
                _budget_line(
                    tests={"count": 4100, "seconds": 1, "groups": [["tests/e2e", 0.01, 1000]]}
                ),
            ],
            _RESULT,
            id="elapsed-time-independent-of-summary-and-case-times",
        ),
        pytest.param(
            [_budget_line("other", duration_s=400.16), _budget_line(duration_s=460.24)],
            _RESULT | {"gate_s": 460.2, "added_s": 60.1},
            id="round-difference-after-subtraction",
        ),
        pytest.param(
            [
                _budget_line("other", start="2026-10-20T13:00:00+04:00"),
                _budget_line("later", start="2026-10-20T10:00:00-04:00"),
                _budget_line(start="2026-10-20T12:00:00"),
            ],
            _RESULT
            | {"ref_start": "2026-10-20T13:00:00+04:00", "gate_start": "2026-10-20T12:00:00"},
            id="compare-parsed-offsets-and-naive-time",
        ),
        pytest.param(
            [_budget_line("other"), _budget_line(duration_s=0)],
            _RESULT | {"gate_s": 0, "added_s": -400, "est_s": 0.0},
            id="zero-duration-and-negative-growth",
        ),
        pytest.param(
            [
                _budget_line("other"),
                _budget_line(
                    tests={
                        "count": 4100,
                        "groups": [
                            ["tests/unit", 1, 50],
                            [1, 2],
                            "x",
                            ["tests/e2e", "a", 3],
                            ["tests/e2e", 1, True],
                            ["tests/e2e", 120, 1000],
                            ["tests/e2e", 130, 2000],
                        ],
                    }
                ),
            ],
            _RESULT | {"est_s": 12.9},
            id="first-well-formed-matching-group",
        ),
        pytest.param(
            [
                None,
                1,
                "x",
                [],
                *[
                    _budget_line("other", **({"start": "2026-10-20T09:00:00+00:00"} | fields))
                    for fields in [
                        {"duration_s": True},
                        {"duration_s": "60"},
                        {"duration_s": -1},
                        {"start": "yesterday"},
                        {"tests": {"groups": [[1, 2], "x", ["tests/e2e", "a", 3]]}},
                    ]
                ],
                _budget_line("other"),
                _budget_line(),
            ],
            _RESULT,
            id="mixed-json-values",
        ),
        *[
            pytest.param(
                [
                    _budget_line("other"),
                    _budget_line(),
                    _budget_line(
                        "change" if side == "gate" else "other",
                        duration_s=999,
                    )
                    | fields,
                ],
                _RESULT,
                id=f"ignored-{name}-{side}",
            )
            for side in ("gate", "reference")
            for name, fields in [
                ("failed", {"outcome": "failed"}),
                ("integration", {"scope": "integration"}),
                ("attempt", {"stage": "attempt"}),
                ("rerun", {"stage": "rerun"}),
                ("release", {"stage": "release"}),
                ("other-repo", {"repo": "elsewhere"}),
                ("reused", {"outcome": "reused"}),
                ("other-type", {"type": "agent"}),
                ("missing-ticket", {"ticket": None}),
                ("unhashable-ticket", {"ticket": []}),
                ("bool-duration", {"duration_s": True}),
                ("string-duration", {"duration_s": "60"}),
                ("negative-duration", {"duration_s": -1}),
                ("missing-duration", {"duration_s": None}),
                ("nonfinite-duration", {"duration_s": float("inf")}),
                ("huge-duration", {"duration_s": 10**400}),
                ("bad-start", {"start": "yesterday"}),
                ("missing-start", {"start": None}),
            ]
        ],
        *[
            pytest.param(
                [
                    _budget_line("other", **({"tests": tests} if side == "reference" else {})),
                    _budget_line(**({"tests": tests} if side == "gate" else {})),
                ],
                _NO_COUNTS,
                id=f"invalid-summary-{side}-{tests!r}",
            )
            for side in ("gate", "reference")
            for tests in (None, [], {}, {"count": True}, {"count": -1}, {"count": 1.5})
        ],
    ],
)
def test_req180_test_budget(lines, expected):
    before = deepcopy(lines)
    tickets = {"change", "change.1"}
    pair = journal.budget_gates(lines, "r", tickets)
    actual = journal.test_budget(lines, "r", tickets, "tests/e2e")
    assert actual == expected
    if actual is not None:
        assert list(actual) == [
            "gate_s",
            "added_s",
            "noise_s",
            "est_s",
            "added_tests",
            "added_e2e",
            "gate_ticket",
            "gate_start",
            "ref_ticket",
            "ref_start",
        ]
    if expected is None:
        assert pair is None
    else:
        assert pair is not None
        gate, reference = pair
        assert (gate["ticket"], gate["start"]) == (expected["gate_ticket"], expected["gate_start"])
        assert (reference["ticket"], reference["start"]) == (
            expected["ref_ticket"],
            expected["ref_start"],
        )
    assert lines == before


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
