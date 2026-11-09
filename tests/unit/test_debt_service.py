"""The debt service: candidate text frame (REQ-715) and cap plan (REQ-717), ADR-0166."""

from __future__ import annotations

import json

import pytest

from beads_orch.services.debt import Detector, Finding, candidate_text, plan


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
