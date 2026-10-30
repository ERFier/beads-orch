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
    "profile": {"host": None, "gate_workers": None, "nice": 0},
    "like_gates": 1,
    "wall_ref_ticket": "other",
    "wall_ref_start": _REF_START,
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


_P410 = {"gate_workers": 4, "nice": 10}
_PROFILE410 = {"host": None, "gate_workers": 4, "nice": 10}


def _started(line, hour, minute=0):
    return line | {"start": f"2026-10-20T{hour:02d}:{minute:02d}:00+00:00"}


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
                "like_gates": 2,
                "wall_ref_ticket": "older",
                "wall_ref_start": "2026-10-20T09:00:00+00:00",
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
            | {
                "ref_start": "2026-10-20T13:00:00+04:00",
                "wall_ref_start": "2026-10-20T13:00:00+04:00",
                "gate_start": "2026-10-20T12:00:00",
            },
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
            _RESULT | {"like_gates": 2},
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
        pytest.param(
            [
                *[
                    _started(_budget_line(f"prior-{n}", duration_s=400 + n * 20), 1, n)
                    for n in range(10)
                ],
                _budget_line(),
            ],
            _RESULT
            | {
                "noise_s": 148.3,
                "added_s": -120,
                "added_tests": 0,
                "added_e2e": 0,
                "est_s": 0.0,
                "ref_ticket": "prior-9",
                "ref_start": "2026-10-20T01:09:00+00:00",
                "like_gates": 10,
                "wall_ref_ticket": "prior-9",
                "wall_ref_start": "2026-10-20T01:09:00+00:00",
            },
            id="noise-last-ten-prior-gates",
        ),
        pytest.param(
            [
                _started(_budget_line("prior", duration_s=400), 1),
                _started(_budget_line("other", duration_s=420), 2),
                _budget_line(),
            ],
            _RESULT
            | {
                "ref_start": "2026-10-20T02:00:00+00:00",
                "wall_ref_start": "2026-10-20T02:00:00+00:00",
                "like_gates": 2,
                "noise_s": None,
                "added_s": 40,
            },
            id="noise-under-minimum",
        ),
        pytest.param(
            [
                _started(_budget_line("eligible-a", duration_s=400), 1),
                _started(_budget_line("eligible-b", duration_s=420), 2),
                _started(_budget_line("other", duration_s=440), 3),
                _started(_budget_line("change.1", duration_s=900), 11),
                _started(_budget_line("failed", outcome="failed", duration_s=900), 10),
                _started(_budget_line("integration", scope="integration", duration_s=900), 10, 10),
                _started(_budget_line("elsewhere", repo="elsewhere", duration_s=900), 10, 20),
                _budget_line(),
            ],
            _RESULT
            | {
                "noise_s": 59.3,
                "added_s": 20,
                "ref_start": "2026-10-20T03:00:00+00:00",
                "wall_ref_start": "2026-10-20T03:00:00+00:00",
                "like_gates": 3,
            },
            id="noise-excludes-change-failed-integration-and-other-repo",
        ),
        pytest.param(
            [
                *[
                    _started(_budget_line(f"like-{n}", duration_s=400 + n * 20, **_P410), 1 + n)
                    for n in range(3)
                ],
                _started(_budget_line("foreign-a", duration_s=900), 5),
                _started(_budget_line("foreign-b", duration_s=1500, gate_workers=2), 6),
                _budget_line("other", duration_s=900),
                _budget_line(**_P410),
            ],
            _RESULT
            | {
                "added_s": 20.0,
                "noise_s": 59.3,
                "added_tests": 100,
                "ref_start": _REF_START,
                "profile": _PROFILE410,
                "like_gates": 3,
                "wall_ref_ticket": "like-2",
                "wall_ref_start": "2026-10-20T03:00:00+00:00",
            },
            id="gates-of-another-profile",
        ),
        pytest.param(
            [
                _budget_line(
                    "other",
                    tests={
                        "count": 2940,
                        "groups": [["tests/e2e", 4000, 980], ["tests/unit", 1000, 1960]],
                    },
                ),
                _budget_line(
                    duration_s=500,
                    tests={
                        "count": 3000,
                        "groups": [["tests/e2e", 4000, 1000], ["tests/unit", 1000, 2000]],
                    },
                ),
            ],
            _RESULT
            | {
                "gate_s": 500.0,
                "added_s": 100.0,
                "added_tests": 60,
                "added_e2e": 20,
                "est_s": 10.0,
            },
            id="estimate-weighted-group-rates",
        ),
        pytest.param(
            [
                _budget_line(
                    "other",
                    tests={
                        "count": 100,
                        "groups": [["tests/e2e", 40, 100], ["tests/old", 20, 10]],
                    },
                ),
                _budget_line(
                    tests={"count": 90, "groups": [["tests/e2e", 40, 90]]},
                ),
            ],
            _RESULT | {"added_tests": -10, "added_e2e": -10, "est_s": -281.1},
            id="negative-estimate-and-reference-only-group-rate",
        ),
        pytest.param(
            [
                _budget_line("other"),
                _budget_line(tests={"count": 4100, "groups": [["tests/unit", 0, 5]]}),
            ],
            _RESULT | {"est_s": None, "added_e2e": -980},
            id="estimate-with-zero-group-seconds",
        ),
        pytest.param(
            [
                _budget_line(
                    "other",
                    tests={"count": 4100, "groups": [["tests/unit", 2, 5]]},
                ),
                _budget_line(
                    tests={
                        "count": 4100,
                        "groups": [
                            ["tests/unit", 2, 5],
                            ["tests/drop-zero", 1, 0],
                            ["tests/drop-negative", 1, -1],
                            ["tests/drop-bool", 1, True],
                            ["tests/drop-string", 1, "3"],
                            ["tests/drop-nan", float("nan"), 1],
                            ["tests/drop-inf", float("inf"), 1],
                            ["tests/drop-negative-seconds", -1, 1],
                            ["tests/unit", 100, 500],
                        ],
                    }
                ),
            ],
            _RESULT | {"est_s": 0.0, "added_e2e": 0, "added_tests": 0},
            id="estimate-drops-malformed-entries-and-keeps-first-duplicate",
        ),
        pytest.param(
            [
                _budget_line("other", tests={"count": 4000, "groups": [["tests/e2e", 100, 980]]}),
                _budget_line(tests={"count": 4100, "groups": 5}),
            ],
            _RESULT | {"est_s": None, "added_e2e": -980},
            id="estimate-non-list-groups",
        ),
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
            "profile",
            "like_gates",
            "wall_ref_ticket",
            "wall_ref_start",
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
            {
                "test_budget_s": 30,
                "integration_branches": True,
                "test_command": 'pytest ${ORCH_GATE_REPORT:+--junitxml="$ORCH_GATE_REPORT/p.xml"}',
            },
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
            {
                "test_budget_s": 30,
                "integration_branches": True,
                "test_command": 'pytest ${ORCH_GATE_REPORT:+--junitxml="$ORCH_GATE_REPORT/p.xml"}',
            },
            True,
            Result("ok", "test budget 30 s, - e2e tests in tests/e2e"),
        ),
    ],
)
def test_req182_c_doctor_test_budget(repo, journal, expected, tmp_path, monkeypatch):
    from beads_orch import journal as journal_module

    monkeypatch.setattr(journal_module, "path", lambda: tmp_path / "journal.jsonl")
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


def _doctor_budget_ctx(repo):
    cfg = SimpleNamespace(repos={"r": repo}, general={"journal": True})
    return doctor.Context(cfg=cfg, config_error=None, repos=("r",), tools=(), item="r")


def _write_doctor_journal(path, *lines):
    import json

    path.write_text("".join(json.dumps(line) + "\n" for line in lines))


def test_req382_command_without_a_report(monkeypatch, tmp_path):
    monkeypatch.setattr(journal, "path", lambda: tmp_path / "journal.jsonl")
    result = doctor._test_budget(
        _doctor_budget_ctx(
            {"test_budget_s": 30, "integration_branches": True, "test_command": "go test ./..."}
        )
    )[0]
    assert result.status == "warn"
    assert "ORCH_GATE_REPORT" in result.message
    assert "Gates in other languages" in result.hint


def test_req382_journal_shows_a_report(monkeypatch, tmp_path):
    monkeypatch.setattr(journal, "path", lambda: tmp_path / "journal.jsonl")
    _write_doctor_journal(
        tmp_path / "journal.jsonl",
        {
            "v": 1,
            "type": "gate",
            "repo": "r",
            "stage": "merge",
            "scope": "full",
            "outcome": "passed",
        },
        {
            "v": 1,
            "type": "gate",
            "repo": "r",
            "stage": "merge",
            "scope": "full",
            "outcome": "passed",
            "tests": {},
        },
    )
    result = doctor._test_budget(
        _doctor_budget_ctx(
            {"test_budget_s": 30, "integration_branches": True, "test_command": "make test"}
        )
    )[0]
    assert result.status == "ok"


def test_req382_journal_shows_no_report(monkeypatch, tmp_path):
    monkeypatch.setattr(journal, "path", lambda: tmp_path / "journal.jsonl")
    _write_doctor_journal(
        tmp_path / "journal.jsonl",
        {
            "v": 1,
            "type": "gate",
            "repo": "r",
            "stage": "merge",
            "scope": "full",
            "outcome": "passed",
            "rules": ["x"],
            "tests": {},
        },
        {
            "v": 1,
            "type": "gate",
            "repo": "r",
            "stage": "merge",
            "scope": "full",
            "outcome": "failed",
        },
        {
            "v": 1,
            "type": "gate",
            "repo": "other",
            "stage": "merge",
            "scope": "full",
            "outcome": "passed",
        },
        {
            "v": 1,
            "type": "gate",
            "repo": "r",
            "stage": "merge",
            "scope": "full",
            "outcome": "passed",
        },
    )
    result = doctor._test_budget(
        _doctor_budget_ctx(
            {
                "test_budget_s": 30,
                "integration_branches": True,
                "test_command": "${ORCH_GATE_REPORT}",
            }
        )
    )[0]
    assert result.status == "warn"
    assert "newest full merge gate" in result.message


def test_req382_no_budget_does_not_read_journal(monkeypatch):
    monkeypatch.setattr(journal, "read", lambda: (_ for _ in ()).throw(AssertionError()))
    result = doctor._test_budget(_doctor_budget_ctx({}))[0]
    assert result == Result("ok", "no test budget")


@pytest.mark.parametrize(
    ("rule", "expected"),
    [
        ({"command": "run $ORCH_GATE_REPORT", "stages": ["base"]}, "ok"),
        ({"command": "run $ORCH_GATE_REPORT", "stages": ["attempt"]}, "warn"),
    ],
)
def test_req382_gate_rule_report_command(monkeypatch, tmp_path, rule, expected):
    monkeypatch.setattr(journal, "path", lambda: tmp_path / "journal.jsonl")
    result = doctor._test_budget(
        _doctor_budget_ctx(
            {"test_budget_s": 30, "integration_branches": True, "gate_rules": [rule]}
        )
    )[0]
    assert result.status == expected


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


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        pytest.param(
            [
                *[_started(_budget_line(f"old-{n}", duration_s=500 + n), 1, n) for n in range(10)],
                _budget_line("other", duration_s=539.1),
                _budget_line(duration_s=929.9, **_P410),
            ],
            {
                "added_s": None,
                "noise_s": None,
                "like_gates": 0,
                "profile": _PROFILE410,
                "wall_ref_ticket": None,
                "wall_ref_start": None,
            },
            id="reference-from-another-profile",
        ),
        pytest.param(
            [
                _started(_budget_line("like", duration_s=899.9, **_P410), 1),
                _budget_line("other"),
                _budget_line(duration_s=929.9, **_P410),
            ],
            {
                "added_s": 30.0,
                "noise_s": None,
                "like_gates": 1,
                "profile": _PROFILE410,
                "wall_ref_ticket": "like",
                "wall_ref_start": "2026-10-20T01:00:00+00:00",
            },
            id="like-reference-before-another-profile",
        ),
        pytest.param(
            [_budget_line("other"), _budget_line()],
            {
                "added_s": 60.0,
                "noise_s": None,
                "like_gates": 1,
                "profile": {"host": None, "gate_workers": None, "nice": 0},
                "wall_ref_ticket": "other",
                "wall_ref_start": _REF_START,
            },
            id="older-lines",
        ),
        pytest.param(
            [_budget_line("other"), _budget_line(nice=99)],
            {
                "added_s": None,
                "noise_s": None,
                "like_gates": 0,
                "profile": None,
                "wall_ref_ticket": None,
                "wall_ref_start": None,
            },
            id="unknown-profile-matches-nothing",
        ),
    ],
)
def test_req284_like_gates(lines, expected):
    actual = journal.test_budget(lines, "r", {"change"}, "tests/e2e")
    assert actual is not None
    assert {k: actual[k] for k in expected} == expected
    # counts and the estimate keep R as their reference
    assert (actual["added_tests"], actual["added_e2e"]) == (100, 20)
    assert actual["est_s"] is not None
    assert actual["ref_ticket"] == "other"


@pytest.mark.req("REQ-325")
def test_req325_budget():
    ref = _budget_line("other")
    assert journal.test_budget([ref, _budget_line(rules=["docs"])], "r", {"change"}, "") is None
    assert journal.test_budget([ref, _budget_line(rules=[])], "r", {"change"}, "") is not None
