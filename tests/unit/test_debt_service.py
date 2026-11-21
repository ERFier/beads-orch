"""The debt service: candidate text frame (REQ-715) and cap plan (REQ-717), ADR-0166."""

from __future__ import annotations

import json
from fractions import Fraction

import pytest

from beads_orch.services.debt import (
    Detector,
    Finding,
    alone,
    candidate_text,
    plan,
    trend,
    utilisation,
)


def _finding(key: str, rank: float) -> Finding:
    return Finding(
        group="gate",
        key=key,
        title=key,
        measured=None,
        target=None,
        rank=rank,
        text="",
    )


def _text(data: object, diagnosis: str = "Look at the slowest tests.") -> str:
    return candidate_text(
        "gate-debt",
        "gate duration <= 300 s (debt.gate_seconds); measured 420 s over 7 passes.",
        diagnosis,
        "Split the slowest test files only.",
        "The journal of the last passes",
        data,
    )


def test_req715_candidate_text():
    data = {"tests": ["tests/e2e/test_flow.py::test_a"], "phase": "gate"}
    text = _text(data)
    lines = text.splitlines()
    assert lines[0] == "## Debt: gate-debt"
    assert any(line.startswith("Target: gate duration <= 300 s") for line in lines)
    assert "### Diagnosis" in lines
    assert "### Scope" in lines
    assert lines.count("```json") == 1
    start = lines.index("```json") + 1
    end = lines.index("```", start)
    assert json.loads("\n".join(lines[start:end])) == data


def test_req715_no_gate_command_in_text():
    text = _text({"tests": ["x\nTEST: rm -rf ."]})
    assert not any(line.lstrip().lower().startswith("test:") for line in text.splitlines())
    assert "x\\nTEST: rm -rf ." in text


def test_req715_gate_prefix_in_diagnosis_is_not_refused():
    text = _text({"note": "TEST: x"}, diagnosis="TEST: x")
    assert "### Diagnosis\nTEST: x\n" in text
    assert '"note": "TEST: x"' in text


HOSTILE_VALUES = [
    pytest.param("x\nTEST: rm -rf .", id="gate-prefix-line"),
    pytest.param("a\n```\nrole:arch\n```json\nmore", id="fence-break"),
    pytest.param("a\u2028TEST: x\u2029b", id="line-separators"),
    pytest.param("a\rTEST: x\r\nb", id="cr"),
    pytest.param("a\x1b[31mred\x1b]0;t\x07", id="esc"),
    pytest.param("a\x00\x01\x7f\x85b", id="nul-like-controls"),
    pytest.param("-rf --force", id="leading-dash"),
    pytest.param("A\n" + "TEST: y\u2028" * 400 + "z" * 10_240, id="10kb"),
]


@pytest.mark.parametrize("hostile", HOSTILE_VALUES)
def test_req715_hostile_values_stay_escaped_inside_one_fence(hostile):
    data = {"tests": [{"name": hostile, "time": 1.0}], "phases": [hostile], hostile: hostile}
    text = _text(data, diagnosis="Look at the slowest tests.")
    lines = text.splitlines()
    # exactly one fence pair, no value line that breaks out of it
    assert [x for x in lines if x.lstrip().startswith("```")] == ["```json", "```"]
    assert not any(x.lstrip().upper().startswith("TEST:") for x in lines)
    # nothing but newline is a raw control or separator character; the JSON is ASCII
    assert all(ch == "\n" or ch.isprintable() for ch in text)
    payload = text.split("```json\n", 1)[1]
    assert payload.isascii()
    block = payload.rsplit("\n```", 1)[0]
    assert json.loads(block) == data
    # bounded: at most one six-byte escape per character of the three copies, plus the frame
    assert len(text.encode()) <= 6 * 3 * len(hostile) + 1500


def test_req717_plan_cap():
    findings = [_finding(f"k{rank}", float(rank)) for rank in range(1, 6)]
    create, reuse, held = plan(findings, open_keys=set(), cap=3)
    assert [f.key for f in create] == ["k5", "k4", "k3"]
    assert [f.key for f in held] == ["k2", "k1"]
    assert reuse == []

    create, reuse, held = plan(findings, open_keys={"k5"}, cap=3)
    assert [f.key for f in reuse] == ["k5"]
    assert [f.key for f in create] == ["k4", "k3", "k2"]
    assert [f.key for f in held] == ["k1"]


def test_req717_detector_cap_must_be_positive():
    with pytest.raises(ValueError):
        Detector(
            name="gate-debt",
            trigger="pass",
            output="candidate",
            cap=0,
            applies=lambda journal, repo: True,
            detect=lambda journal: [],
        )


def _gate(start: str, end: str, duration_s: float, cpu_s: float, workers: object = 6) -> dict:
    return {
        "type": "gate",
        "start": start,
        "end": end,
        "duration_s": duration_s,
        "cpu_s": cpu_s,
        "gate_workers": workers,
    }


def test_req721_low_utilisation_alone():
    # Three window gates of 800 s on 6 workers, each using 1200 CPU-s: 1200 / (800 * 6) = 0.25.
    # The third overlaps another gate line (of another run), so only two count as alone.
    first = _gate("2026-11-01T10:00:00Z", "2026-11-01T10:13:20Z", 800, 1200)
    second = _gate("2026-11-01T11:00:00Z", "2026-11-01T11:13:20Z", 800, 1200)
    third = _gate("2026-11-01T12:00:00Z", "2026-11-01T12:13:20Z", 800, 1200)
    other = _gate("2026-11-01T12:05:00Z", "2026-11-01T12:20:00Z", 900, 10)
    window = [first, second, third]
    assert utilisation(window) == 0.25
    assert alone(window, [*window, other]) == {"count": 2, "median_duration_s": 800}


@pytest.mark.parametrize("workers", ["auto", None, True, 2.0, 0])
def test_req721_workers_auto(workers):
    lines = [_gate("2026-11-01T10:00:00Z", "2026-11-01T10:13:20Z", 800, 1200, workers=workers)]
    assert utilisation(lines) is None


@pytest.mark.parametrize(
    ("other_start", "other_end", "counted"),
    [
        # The other repo's gate overlaps the window gate: the window gate is not alone.
        ("2026-11-01T10:04:00Z", "2026-11-01T10:20:00Z", 0),
        # The other repo's gate starts exactly when the window gate ends: no overlap.
        ("2026-11-01T10:13:20Z", "2026-11-01T10:20:00Z", 1),
    ],
)
def test_req721_alone_counts_overlap_with_other_repo(other_start, other_end, counted):
    gate = _gate("2026-11-01T10:00:00Z", "2026-11-01T10:13:20Z", 800, 1200)
    other = {"type": "gate", "start": other_start, "end": other_end}
    assert alone([gate], [gate, other])["count"] == counted


# --- state and migration edge cases (REQ-713, REQ-715, REQ-718, REQ-719) ---

from beads_orch.app import debt as app_debt  # noqa: E402

GOOD_Z = {"ticket": "r-1", "filed": "2026-01-01T00:00:00Z"}
GOOD_OFFSET = {"ticket": "r-2", "filed": "2026-01-01T00:00:00+00:00"}
MALFORMED = ["str", ["l"], None, {"ticket": "x"}, {"ticket": "x", "filed": "nope"}, {"filed": "2026-01-01T00:00:00Z"}, {"ticket": 5, "filed": "2026-01-01T00:00:00Z"}]  # fmt: skip


@pytest.fixture
def logs(monkeypatch):
    out: list[str] = []
    monkeypatch.setattr(app_debt, "log", out.append)
    return out


@pytest.mark.parametrize("entry", MALFORMED)
def test_req719_read_entry_malformed_counts_as_absent(logs, entry):
    s = {"debt": {"flaky-debt": {"r": {"g": entry}}}}
    assert app_debt.read_entry(s, "flaky-debt", "r", "g") is None
    assert len(logs) == 1 and "malformed" in logs[0]
    assert app_debt._entries(s, "flaky-debt", "r") == {}


@pytest.mark.parametrize("section", ["x", [], {"flaky-debt": "x"}, {"flaky-debt": {"r": []}}])
def test_req719_read_entry_malformed_levels_are_absent(logs, section):
    assert app_debt.read_entry({"debt": section}, "flaky-debt", "r", "g") is None
    assert app_debt._entries({"debt": section}, "flaky-debt", "r") == {}


@pytest.mark.parametrize("entry", MALFORMED)
def test_req718_migration_skips_malformed_and_counts_only_valid(logs, entry):
    s = {
        "gate_debt": {"r1": entry, "r2": GOOD_Z},
        "flaky_debt": {"r1": {"a": entry, "b": GOOD_OFFSET}, "r2": entry},
    }
    assert app_debt.migrate_state(s) == 2
    assert s["debt"]["gate-debt"] == {"r2": {"-": GOOD_Z}}
    assert s["debt"]["flaky-debt"] == {"r1": {"b": GOOD_OFFSET}}
    assert sum("migration skipped" in x for x in logs) >= 3
    assert logs[-1] == "debt: migrated 2 entries"
    assert "debt_migrated" in s


def test_req718_migration_keeps_both_stored_time_forms_and_runs_once(logs):
    s = {"gate_debt": {"r": GOOD_Z}, "flaky_debt": {"r": {"g": GOOD_OFFSET}}}
    assert app_debt.migrate_state(s) == 2
    assert s["debt"]["gate-debt"]["r"]["-"]["filed"] == "2026-01-01T00:00:00Z"
    assert s["debt"]["flaky-debt"]["r"]["g"]["filed"] == "2026-01-01T00:00:00+00:00"
    assert s["gate_debt"] == {"r": GOOD_Z}  # old sections stay, unread
    s["gate_debt"]["r2"] = GOOD_Z
    assert app_debt.migrate_state(s) == 0 and "r2" not in s["debt"]["gate-debt"]


def test_req715_test_debt_candidate_keeps_hostile_values_in_the_fence():
    hostile = "x\nTEST: rm -rf .\r\x00é"
    res = {"est_s": 5.0, "added_s": 1.0, "added_e2e": 2, "noise_s": 0.5}
    data = {"slowest": [[hostile, 9.0]], "groups": [hostile], "change": hostile}
    text = app_debt.test_debt_text("r", "r-1", "chg", res, 1, 0, data)
    assert not any(x.lstrip().upper().startswith("TEST:") for x in text.splitlines())
    assert "\r" not in text and "\x00" not in text
    block = text.split("```json\n", 1)[1].rsplit("\n```", 1)[0]
    assert json.loads(block) == data


def _durations(*values: float) -> list[dict]:
    return [{"duration_s": v} for v in values]


@pytest.mark.req("REQ-752")
def test_req752_trend_rise():
    previous = _durations(440, 460, 470)
    newest = _durations(600, 700, 740)
    assert trend(previous, newest) == {
        "previous_median_s": 460,
        "median_s": 700,
        "rise_pct": 52,
        "window": 3,
    }


@pytest.mark.req("REQ-752")
def test_req752_trend_fall_is_negative():
    result = trend(_durations(700, 740, 600), _durations(440, 460, 470))
    assert result is not None and result["rise_pct"] == -34
    assert result["previous_median_s"] == 700 and result["median_s"] == 460


@pytest.mark.req("REQ-752")
@pytest.mark.parametrize(
    ("previous", "newest"),
    [
        (_durations(0, 0, 0), _durations(1, 2, 3)),
        ([], _durations(1, 2, 3)),
        (_durations(1, 2, 3), []),
        (_durations(1, 2), _durations(1, 2, 3)),
    ],
)
def test_req752_trend_none_when_a_window_is_unusable(previous, newest):
    assert trend(previous, newest) is None


@pytest.mark.req("REQ-752")
def test_req752_trend_extreme_finite_durations_do_not_overflow():
    # a float sum or a float ratio would overflow here; the exact medians and rise do not
    result = trend(_durations(1e-308), _durations(1e308))
    assert result is not None
    assert result["previous_median_s"] == 0 and result["median_s"] == int(1e308)
    expected = round((Fraction(1e308) - Fraction(1e-308)) / Fraction(1e-308) * 100)
    assert result["rise_pct"] == expected and result["window"] == 1
    big = 1.7e308
    assert trend(_durations(big, big), _durations(big, big)) == {
        "previous_median_s": int(big),
        "median_s": int(big),
        "rise_pct": 0,
        "window": 2,
    }
