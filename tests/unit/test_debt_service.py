"""The debt service: candidate text frame (REQ-715) and cap plan (REQ-717), ADR-0166."""

from __future__ import annotations

import json

import pytest

from beads_orch.services.debt import Detector, Finding, alone, candidate_text, plan, utilisation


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
    with pytest.raises(ValueError):
        _text({}, diagnosis="TEST: x")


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
