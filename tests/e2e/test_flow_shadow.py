"""End to end: the flow shadow (ADR-0139) journals no drift on a clean flow and decides nothing."""

from __future__ import annotations

import json
import subprocess

TOOLKIT = "csaf-toolkit"
NO_DRIFT = "flow drift: no drift recorded"


def _journal(ws):
    f = ws.sys / ".orchestra" / "runs.jsonl"
    rows = f.read_text(encoding="utf-8").splitlines() if f.exists() else []
    return [json.loads(x) for x in rows if x.strip()]


def _drift_lines(ws):
    return [x for x in _journal(ws) if x.get("type") == "flow-drift"]


def _create(ws, title, desc):
    return ws.bd(
        TOOLKIT, "create", title, "-t", "task", "-l", "role:impl-simple",
        "-d", desc, "-p", "1",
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


def test_req649_clean_flow(workspace, tmp_path):
    """Clean flow: a red gate, a retry, changes requested, a second review that approves, a merge.

    One `orch run --once` process carries the ticket from its first dispatch to the approval, as
    the shadow keeps its memory in the process.
    """
    ws = workspace()
    marker = tmp_path / "gate-ran-once"
    hook = tmp_path / "review_once.py"
    hook.write_text(
        f"import os\nMARKER = {str(tmp_path / 'review-asked')!r}\n" + REVIEW_ONCE, encoding="utf-8"
    )
    gate = f"if [ -f {marker} ]; then true; else touch {marker}; false; fi"
    tid = _create(ws, "Shadow flow ticket", f"TEST: {gate}\nFAKE_HOOK: {hook}")
    out = ws.orch("run", "--once")
    assert "failed attempt 1" in out and "review requests changes (round 1)" in out, out
    out += ws.drive()
    assert ws.issues(TOOLKIT)[tid]["status"] == "closed" and _merged(ws, tid), out
    assert _drift_lines(ws) == []
    assert "flow drift:" not in out
    assert ws.orch("flow", "drift").strip() == NO_DRIFT


def test_req649_agent_and_ticket_text_never_changes_the_observed_outcome(workspace):
    """Node and outcome names in free text (title, description, summaries) steer nothing."""
    ws = workspace()
    title = "gate-green merged review attempt-gate>merge:no human needed needs-human"
    tid = _create(ws, title, "TEST: true\nmerged gate-red changes_requested approved")
    out = ws.drive()
    assert ws.issues(TOOLKIT)[tid]["status"] == "closed" and _merged(ws, tid), out
    assert "needs-human" not in ws.issues(TOOLKIT)[tid]["labels"]
    assert _drift_lines(ws) == [] and "flow drift:" not in out
    assert ws.orch("flow", "drift").strip() == NO_DRIFT
