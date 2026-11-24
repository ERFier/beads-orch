"""REQ-48 (a), REQ-49, REQ-50: the single gate rerun with the operator's own command.

Unit cases spy on `subprocess.Popen` (and `gitops.sh`) around a direct `gates.run_gate` call on
a temporary git repo; flow cases run the real `orch` against the fakes with a gate that fails on
its first call only (`<tmp>/once` lives outside the worktree).
"""

from __future__ import annotations

import json

import pytest

from tests.integration.test_req_gate_rerun import (
    _docs_ticket,
    _git,
    _once_fail,
    _set_toolkit_keys,
    _state_ticket,
)

pytestmark = pytest.mark.component("gate")


def test_req49_a_first_call_failure_passes_on_rerun_in_attempt_and_merge(workspace, tmp_path):
    ws = workspace()
    _set_toolkit_keys(
        ws, f'test_command = "{_once_fail(tmp_path, "merge-once")}"\ngate_rerun = "true"'
    )
    tid = _docs_ticket(ws, _once_fail(tmp_path, "attempt-once"))
    ws.orch("run", "--once")
    assert (tmp_path / "attempt-once").exists()
    i = ws.issues("csaf-toolkit")[tid]
    assert "ready-to-merge" in i["labels"] and i["status"] != "closed"
    st = _state_ticket(ws, tid)
    assert st["attempts"] == 0 and not any("Attempt with" in h for h in st["history"])
    branch = _git(ws.root / "csaf-toolkit", "branch", "--list", f"*{tid}*")
    assert branch
    assert _git(ws.root / "csaf-toolkit", "log", "--oneline", "develop.." + branch.split()[-1])

    assert not (tmp_path / "merge-once").exists()
    out = ws.approve_and_run(tid)
    assert (tmp_path / "merge-once").exists()
    assert "merged into" in out
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"
    assert _state_ticket(ws, tid)["attempts"] == 0


def test_req49_f_rerun_failure_counts_attempt_in_flow(workspace):
    ws = workspace()
    _set_toolkit_keys(ws, 'test_command = "true"\ngate_rerun = "exit 5"')
    tid = _docs_ticket(ws, "exit 1")
    ws.orch("run", "--once")
    st = _state_ticket(ws, tid)
    assert st["attempts"] >= 1
    assert "ready-to-merge" not in ws.issues("csaf-toolkit")[tid]["labels"]


def test_req50_c_history_entry_is_at_most_1500_characters(workspace):
    ws = workspace()
    _set_toolkit_keys(
        ws,
        'test_command = "true"\ngate_rerun = "head -c 9000 /dev/zero | tr \'\\\\0\' y; exit 1"',
    )
    tid = _docs_ticket(ws, "head -c 9000 /dev/zero | tr '\\0' x; exit 1")
    ws.orch("run", "--once")
    st = _state_ticket(ws, tid)
    entries = [h for h in st["history"] if h.startswith("Attempt with")]
    assert entries
    for e in entries:
        assert len(e.split(": ", 1)[1]) <= 1500


def test_merge_gate_collection_failure_report_is_not_rerun_nor_flaky(workspace, tmp_path):
    report = (
        '<testsuite><testcase classname="" name="::gw1"><error message="collection failure"/>'
        "</testcase></testsuite>"
    )
    merge = f"printf %s '{report}' > \"$ORCH_GATE_REPORT/r.xml\"; exit 1"
    ws = workspace()
    _set_toolkit_keys(
        ws, f'test_command = {json.dumps(merge)}\ngate_rerun = "touch {tmp_path}/rerun"'
    )
    tid = _docs_ticket(ws, "true")
    ws.orch("run", "--once")
    ws.approve_and_run(tid)
    assert not (tmp_path / "rerun").exists()
    i = ws.issues("csaf-toolkit")[tid]
    assert i["status"] != "closed"
    st = _state_ticket(ws, tid)
    assert any("Collection problem" in h for h in st["history"])
    assert not any(
        "flaky" in line.lower() for line in ws.orch("status").splitlines() if tid in line
    )
