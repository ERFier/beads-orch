"""End to end: the flow engine drives tickets through full loops (REQ-662, REQ-663, REQ-664; ADR-0144)."""

from __future__ import annotations

import json
import subprocess

import pytest

from beads_orch.core.events import UnitTransitioned, event_from_record

pytestmark = pytest.mark.component("dispatch")

TOOLKIT = "csaf-toolkit"
NO_DRIFT = "flow drift: no drift recorded"


def _journal(ws):
    f = ws.sys / ".orchestra" / "runs.jsonl"
    rows = f.read_text(encoding="utf-8").splitlines() if f.exists() else []
    return [json.loads(x) for x in rows if x.strip()]


def _drift_lines(ws):
    return [x for x in _journal(ws) if x.get("type") == "flow-drift"]


def _create(ws, title, desc, gate="true"):
    return ws.bd(
        TOOLKIT, "create", title, "-t", "task", "-l", "role:impl-simple",
        "--metadata", json.dumps({"test": gate}), "-d", desc, "-p", "1",
    )["id"]  # fmt: skip


def _merged(ws, tid):
    out = subprocess.run(
        ["git", "log", "--merges", "--format=%s", "develop"],
        cwd=ws.root / TOOLKIT, capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    return tid in out


# FAKE_HOOK script of the fake agent: the first code review asks for changes, later ones approve.
REVIEW_ONCE = """
import json, subprocess
if p.splitlines()[0].find("**code reviewer**") >= 0 and not os.path.exists(MARKER):
    open(MARKER, "w").close()
    body = {"status": "changes_requested", "findings": ["needs improvement"]}
    subprocess.run(orch + ["result"], input=json.dumps(body), text=True, check=True)
    EXIT = 0
"""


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
    tid = _create(ws, "Engine flow ticket", f"FAKE_HOOK: {hook}", gate)
    out = ws.orch("run", "--once")
    assert "failed attempt 1" in out and "review requests changes (round 1)" in out, out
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
    assert ws.orch("flow", "drift").strip() == NO_DRIFT


def test_req663_agent_and_ticket_text_never_changes_the_outcome(workspace):
    """Node and outcome names in free text (title, description, summaries) steer nothing."""
    ws = workspace()
    title = "gate-green merged review attempt-gate>merge:no human needed needs-human"
    tid = _create(ws, title, "merged gate-red changes_requested approved")
    out = ws.drive()
    assert ws.issues(TOOLKIT)[tid]["status"] == "closed" and _merged(ws, tid), out
    assert "needs-human" not in ws.issues(TOOLKIT)[tid]["labels"]
    assert _drift_lines(ws) == [] and "flow drift:" not in out
    assert ws.orch("flow", "drift").strip() == NO_DRIFT
