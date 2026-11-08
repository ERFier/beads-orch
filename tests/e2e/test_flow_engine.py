"""End to end: the flow engine drives one ticket through a full loop (REQ-662, REQ-663, REQ-664)."""

from __future__ import annotations

import json

from beads_orch.core.events import UnitTransitioned, event_from_record

from .test_flow_engine_clean import REVIEW_ONCE, TOOLKIT, _create, _drift_lines, _merged


def _sequences(ws):
    """The `UnitTransitioned` events of the outbox, by unit, in publish order (the events store)."""
    f = ws.sys / ".orchestra" / "state.json"
    section = json.loads(f.read_text(encoding="utf-8")).get("outbox", {})
    out: dict[str, list[tuple[str, str]]] = {}
    for raw in sorted(section.values(), key=lambda r: r["seq"]):
        event = event_from_record(raw["event"])
        if isinstance(event, UnitTransitioned):
            out.setdefault(str(event.unit), []).append((event.before, event.after))
    return out


def test_req663_engine_drives_a_full_flow(workspace, tmp_path):
    ws = workspace()
    marker = tmp_path / "gate-ran-once"
    hook = tmp_path / "review_once.py"
    hook.write_text(
        f"import os\nMARKER = {str(tmp_path / 'review-asked')!r}\n" + REVIEW_ONCE, encoding="utf-8"
    )
    gate = f"if [ -f {marker} ]; then true; else touch {marker}; false; fi"
    tid = _create(ws, "Engine flow ticket", f"TEST: {gate}\nFAKE_HOOK: {hook}")
    out = ws.orch("run", "--once")
    # After the first pass, as in tests/e2e/test_flow.py: waiting for approval, reviews closed.
    issues = ws.issues(TOOLKIT)
    assert issues[tid]["status"] == "in_progress", out
    assert "ready-to-merge" in issues[tid]["labels"], out
    for review, reason in ((f"{tid}.1", "Changes requested"), (f"{tid}.2", "Approved")):
        assert issues[review]["status"] == "closed", out
        assert issues[review]["close_reason"] == reason, out
        assert {"role:review", "review"} <= set(issues[review]["labels"]), out
    out += ws.drive()
    assert ws.issues(TOOLKIT)[tid]["status"] == "closed" and _merged(ws, tid), out

    seq = _sequences(ws)
    attempt = [
        ("implement", "post-run-checks"),
        ("post-run-checks", "attempt-gate"),
    ]
    assert seq[f"ticket:{TOOLKIT}:{tid}"] == [
        ("start", "dispatch"),
        ("dispatch", "implement"),
        *attempt,
        ("attempt-gate", "implement"),  # red gate: retry
        *attempt,
        ("attempt-gate", "review"),
        ("review", "implement"),  # changes requested
        *attempt,
        ("attempt-gate", "review"),
        ("review", "approval"),
        ("approval", "human-approval"),
        ("human-approval", "merge"),
        ("merge", "merged"),
    ]
    assert seq[f"review:{TOOLKIT}:{tid}.1"] == [("start", "run"), ("run", "changes-requested")]
    assert seq[f"review:{TOOLKIT}:{tid}.2"] == [("start", "run"), ("run", "approved")]
    assert len(seq) == 3
    assert _drift_lines(ws) == [] and "flow drift:" not in out
