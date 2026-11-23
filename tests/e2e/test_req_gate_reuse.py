"""REQ-46..REQ-48: gate fingerprint, skip only on an exact match, record after an own green run.

Unit cases call `gate_policy.fingerprint`, `gate_adapter.gate_tree` and `gates.run_gate(..., st=...)`
on a temporary git repo; flow cases run the real `orch` against the fakes with a gate that
appends a line to a counter file (outside the worktree) per run.
"""

from __future__ import annotations

import pytest

from beads_orch.platform.config import C
from tests.integration.test_req_gate_reuse import (
    BAD_RECORDS,
    _clean,
    _docs_ticket,
    _edit_state,
    _git,
    _hold,
    _runs,
    _set_toolkit_keys,
    _setup,
    _state_ticket,
)

pytestmark = pytest.mark.component("gate")


@pytest.fixture
def cfg(monkeypatch):
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    return C.repos["db"]


def test_req46_c_gate_setup_change_reruns_gate(workspace, tmp_path):
    ws = workspace()
    tid, counter = _setup(ws, tmp_path)
    _hold(ws, tid)
    _clean(ws)
    assert _runs(counter) == 1
    cfg = ws.root / "sys" / "orch.toml"
    cfg.write_text(
        cfg.read_text(encoding="utf-8").replace(
            "require_approval = true\n", 'require_approval = true\ngate_setup = "true"\n', 1
        ),
        encoding="utf-8",
    )
    ws.approve_and_run(tid)
    assert _runs(counter) == 2


@pytest.mark.req("REQ-169")
def test_req47_a_dirty_main_then_clean_skips_merge_gate(workspace, tmp_path):
    from beads_orch.platform import journal

    ws = workspace()
    tid, counter = _setup(ws, tmp_path)
    _hold(ws, tid)
    assert _runs(counter) == 1
    first = _state_ticket(ws, tid)["gate_ok"]["commit"]
    assert len(first) == 40
    _clean(ws)
    out = ws.approve_and_run(tid)
    assert _runs(counter) == 1
    assert f"gate skipped, passed on {first} with the same tree and command" in out
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"
    assert _state_ticket(ws, tid)["gate_ok"]["rerun"] is False
    # REQ-169 (d): the refused-then-approved full merge gate reuses its own full record
    lines = journal.read(ws.sys / ".orchestra" / journal.FILE_NAME)
    merge = [x for x in lines if x.get("type") == "gate" and x.get("stage") == "merge"]
    assert merge[0]["outcome"] != "reused" and merge[-1]["outcome"] == "reused"


def test_req47_b_base_commit_between_approves_runs_gate(workspace, tmp_path):
    ws = workspace()
    tid, counter = _setup(ws, tmp_path)
    _hold(ws, tid)
    _clean(ws)
    toolkit = ws.root / "csaf-toolkit"
    (toolkit / "other.txt").write_text("new\n")
    _git(toolkit, "add", "other.txt")
    _git(toolkit, "commit", "-qm", "base")
    ws.approve_and_run(tid)
    assert _runs(counter) == 2


def test_req47_c_switch_off_runs_both_gates(workspace, tmp_path):
    ws = workspace()
    counter = tmp_path / "gate-count"
    _set_toolkit_keys(ws, f'test_command = "echo run >> {counter}"\nreuse_gate_results = false')
    tid = _docs_ticket(ws, f"echo run >> {counter}")
    ws.orch("run", "--once")  # attempt gate: same command, same tree
    assert _runs(counter) == 1
    ws.approve_and_run(tid)
    assert _runs(counter) == 2
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"


# The integration tier runs every shape through `run_gate`; two stand for the flow.
@pytest.mark.parametrize("bad", [p for p in BAD_RECORDS if p.id in ("absent", "string")])
def test_req47_d_unusable_record_runs_gate_without_error(workspace, tmp_path, bad):
    ws = workspace()
    tid, counter = _setup(ws, tmp_path)
    _hold(ws, tid)
    _clean(ws)

    def damage(t):
        if bad is None:
            t.pop("gate_ok", None)
        else:
            t["gate_ok"] = bad

    _edit_state(ws, tid, damage)
    out = ws.approve_and_run(tid)
    assert "Traceback" not in out
    assert _runs(counter) == 2
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"


@pytest.mark.req("REQ-169")
def test_req169_attempt_pass_with_the_repo_command_is_not_reused_by_the_merge_gate(
    workspace, tmp_path
):
    from beads_orch.platform import journal

    ws = workspace()
    counter = tmp_path / "gate-count"
    _set_toolkit_keys(ws, f'test_command = "echo run >> {counter}"')
    tid = _docs_ticket(ws, f"echo run >> {counter}")
    ws.orch("run", "--once")  # attempt gate: the same command as the merge gate, same tree
    assert _runs(counter) == 1
    ws.approve_and_run(tid)
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"
    assert _runs(counter) == 2  # the merge gate wrote the marker again
    lines = journal.read(ws.sys / ".orchestra" / journal.FILE_NAME)
    merge = [x for x in lines if x.get("type") == "gate" and x.get("stage") == "merge"]
    assert merge and all(x["outcome"] != "reused" for x in merge)
