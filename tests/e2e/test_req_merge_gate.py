"""REQ-31 (a)-(d) and REQ-30 (c): merge gate selection and setup failure at approve, end to end."""

from __future__ import annotations

import json
import subprocess

import pytest

from tests.e2e.test_flow import _state_ticket

pytestmark = pytest.mark.component("gate")


def _set_keys(ws, keys):
    path = ws.root / "sys" / "orch.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            'require_approval = true\ntest_command = "true"',
            "require_approval = true\n" + keys,
        ),
        encoding="utf-8",
    )


def _develop(ws):
    return subprocess.run(
        ["git", "rev-parse", "develop"],
        cwd=ws.root / "csaf-toolkit",
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _ticket(ws, test):
    """A docs ticket whose gate command is `test`; None: no gate command, plain description."""
    meta = ["--metadata", json.dumps({"test": test})] if test else ["-d", "no test line here"]
    return ws.bd(
        "csaf-toolkit", "create", "Update readme", "-t", "docs", "-l", "role:arch", *meta,
        "-p", "1",
    )["id"]  # fmt: skip


def _labels(ws, tid):
    return ws.issues("csaf-toolkit")[tid]["labels"]


def _markers(ws, name):
    return list(ws.root.rglob(name))


def _clear(ws, name):
    for m in _markers(ws, name):
        m.unlink()


def test_req31_a_trivial_test_line_does_not_pass_merge_gate(workspace):
    ws = workspace()
    _set_keys(ws, 'test_command = "false"')
    tid = _ticket(ws, "true")
    ws.orch("run", "--once")
    assert "ready-to-merge" in _labels(ws, tid)
    assert _state_ticket(ws, "csaf-toolkit", tid)["attempts"] == 0
    before = _develop(ws)
    out = ws.approve_and_run(tid)
    assert "merged into" not in out
    i = ws.issues("csaf-toolkit")[tid]
    assert i["status"] == "open"
    assert "ready-to-merge" not in i["labels"]
    assert f"{tid}: approval removed, sent back" in out
    assert _develop(ws) == before
    # the same loop pass starts the sent-back ticket again, so only the send-back is asserted
    assert _state_ticket(ws, "csaf-toolkit", tid)["sendbacks"] == 1
    findings = _state_ticket(ws, "csaf-toolkit", tid)["findings"]
    assert "Acceptance gate failed (false)" in findings


def test_req31_b_empty_test_command_falls_back_to_test_line(workspace, tmp_path):
    ws = workspace()
    _set_keys(ws, 'test_command = ""')
    # The counter lives outside every repo, so git content cannot fake a merge-gate run.
    runs = tmp_path / "gate-runs"
    tid = _ticket(ws, f"echo run >> {runs}")
    ws.orch("run", "--once")
    assert "ready-to-merge" in _labels(ws, tid)
    assert len(runs.read_text(encoding="utf-8").splitlines()) == 1
    # The base branch moves, so the tree differs from the attempt gate's and the gate is not reused.
    toolkit = ws.root / "csaf-toolkit"
    (toolkit / "base-change.txt").write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "add", "base-change.txt"], cwd=toolkit, check=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@e", "commit", "-qm", "base"],
        cwd=toolkit,
        check=True,
    )
    before = _develop(ws)
    out = ws.approve_and_run(tid)
    assert "merged into" in out
    assert len(runs.read_text(encoding="utf-8").splitlines()) == 2, (
        "merge gate did not run the test command"
    )
    assert _develop(ws) != before
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"


def test_req31_c_both_empty_merges(workspace):
    ws = workspace()
    _set_keys(ws, 'test_command = ""')
    tid = _ticket(ws, None)
    ws.orch("run", "--once")
    assert "ready-to-merge" in _labels(ws, tid)
    before = _develop(ws)
    out = ws.approve_and_run(tid)
    assert "merged into" in out
    assert _develop(ws) != before
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"


def test_req31_d_attempt_gate_runs_test_line_not_test_command(workspace):
    ws = workspace()
    _set_keys(ws, 'test_command = "false"')
    tid = _ticket(ws, "touch attempt-marker")
    ws.orch("run", "--once")
    assert _markers(ws, "attempt-marker"), "attempt gate did not run the test command"
    assert "ready-to-merge" in _labels(ws, tid)
    assert _state_ticket(ws, "csaf-toolkit", tid)["attempts"] == 0
    _clear(ws, "attempt-marker")
    ws.approve_and_run(tid)
    assert not _markers(ws, "attempt-marker"), "merge gate ran the test command"


def test_req31_narrowed_test_line_does_not_hide_failure_outside_selection(workspace):
    ws = workspace()
    _set_keys(ws, 'test_command = "test -f file-that-does-not-exist"')
    tid = _ticket(ws, "test -f README")
    ws.orch("run", "--once")
    assert "ready-to-merge" in _labels(ws, tid)
    before = _develop(ws)
    out = ws.approve_and_run(tid)
    assert "merged into" not in out
    assert ws.issues("csaf-toolkit")[tid]["status"] == "open"
    assert _develop(ws) == before


def test_req30_c_gate_setup_failure_at_approve_holds_ticket(workspace):
    ws = workspace()
    tid = _ticket(ws, "true")
    ws.orch("run", "--once")
    assert "ready-to-merge" in _labels(ws, tid)
    role_before = [x for x in _labels(ws, tid) if x.startswith("role:")]
    findings_before = (_state_ticket(ws, "csaf-toolkit", tid) or {}).get("findings")
    _set_keys(ws, 'test_command = "true"\ngate_setup = "false"')
    before = _develop(ws)
    out = ws.approve_and_run(tid)
    assert "merged into" not in out
    labels = _labels(ws, tid)
    assert "ready-to-merge" in labels and "needs-human" in labels
    assert [x for x in labels if x.startswith("role:")] == role_before
    assert ws.issues("csaf-toolkit")[tid]["status"] != "closed"
    assert _develop(ws) == before
    assert (_state_ticket(ws, "csaf-toolkit", tid) or {}).get("findings") == findings_before


def test_ticket_merge_survives_a_failing_close(workspace, monkeypatch):
    ws = workspace()
    _set_keys(ws, 'test_command = ""')
    tid = _ticket(ws, None)
    ws.orch("run", "--once")
    assert "ready-to-merge" in _labels(ws, tid)
    before = _develop(ws)
    with monkeypatch.context() as m:
        m.setenv("FAKE_BD_FAIL", "close ")
        out = ws.approve_and_run(tid)
    merged = _develop(ws)
    toolkit = ws.root / "csaf-toolkit"
    assert merged != before
    assert "Traceback" not in out
    assert "could not close the ticket after the merge" in out
    assert ws.issues("csaf-toolkit")[tid]["status"] != "closed"
    assert "ready-to-merge" not in _labels(ws, tid)
    # a later pass goes on and does not merge the accepted work again
    ws.orch("run", "--once")
    assert _develop(ws) == merged
    count = subprocess.run(
        ["git", "rev-list", "--count", "--merges", f"{before}..develop"],
        cwd=toolkit,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert count == "1"
