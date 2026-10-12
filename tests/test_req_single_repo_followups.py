"""REQ-57 (b), REQ-58 (a)-(b) and REQ-60 (a)-(c): follow-ups and decisions by repo level.

REQ-58 runs in-process (`kinds._file_new_threats` with a fake `bd`), the review path being
heavier than the routing it proves; REQ-57 and REQ-60 drive `orch` end to end with the fakes.
"""

from __future__ import annotations

import json

import pytest

from beads_orch import kinds
from beads_orch.config import C

THREATS = {"new_threats": [{"threat": "x", "system": True}, {"threat": "y"}]}
MITIGATIONS = (
    b'{"status": "done", "summary": "s", "new_mitigations": [{"id": "REQ-1", "measure": "m"}]}'
)


def _threat_tickets(ws, repo):
    return [x for x in ws.issues(repo).values() if x["title"].startswith("Update threat model:")]


def _decisions(ws, repo):
    return [x for x in ws.issues(repo).values() if x["title"].startswith("Document decision")]


def _answer_files(ws, repo):
    return list((ws.sys / ".orchestra" / "questions").glob(f"{repo}__*.json"))


@pytest.mark.e2e
def test_req57_b_single_repo_mitigations_planned_with_plan_role(workspace, tmp_path):
    ws = workspace(single=True)
    hook = tmp_path / "hook.py"
    hook.write_text(f"open('.orch-result.json', 'wb').write({MITIGATIONS!r})\nEXIT = 0\n")
    tid = ws.bd(
        "app",
        "create",
        "Hand-written result",
        "-t",
        "task",
        "-l",
        "role:security-arch",
        "-d",
        f"TEST: true\nFAKE_HOOK: {hook}",
        "-p",
        "1",
    )["id"]
    ws.orch("run", "--once")
    plans = [
        x for x in ws.issues("app").values() if x["title"] == f"Plan security measures from {tid}"
    ]
    assert len(plans) == 1
    assert "role:plan" in plans[0]["labels"]
    assert "role:system-plan" not in plans[0]["labels"]


def test_req58_a_single_repo_threats_stay_in_app(workspace):
    ws = workspace(single=True)
    C.__init__()
    C.load(ws.sys / "orch.toml")
    kinds._file_new_threats("app", "r1", "t1", {"priority": 2}, THREATS)
    found = _threat_tickets(ws, "app")
    assert len(found) == 2
    for x in found:
        assert "role:security-arch" in x["labels"]
        assert not any(label.startswith("role:system-") for label in x["labels"])


def test_req58_b_multi_repo_system_threat_goes_to_sys(workspace):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    kinds._file_new_threats("csaf-toolkit", "r1", "t1", {"priority": 2}, THREATS)
    in_sys = _threat_tickets(ws, "sys")
    in_repo = _threat_tickets(ws, "csaf-toolkit")
    assert len(in_sys) == 1
    assert "role:system-security-arch" in in_sys[0]["labels"]
    assert len(in_repo) == 1
    assert "role:security-arch" in in_repo[0]["labels"]
    assert "role:system-security-arch" not in in_repo[0]["labels"]


@pytest.mark.e2e
def test_req60_a_single_repo_general_answer_documents_in_app(workspace):
    ws = workspace(single=True)
    tid = ws.bd("app", "create", "Worker task")["id"]
    ws.orch("ask", "--blocks", tid, "--question", "Q?", "--answerer", "opus", "--db", "app")
    ws.orch("run", "--once")
    found = _decisions(ws, "app")
    assert len(found) == 1
    assert "role:arch" in found[0]["labels"]
    assert "branch:docs" in found[0]["labels"]
    assert "role:system-arch" not in found[0]["labels"]


@pytest.mark.e2e
def test_req60_b_single_repo_answer_attributed_to_architect(workspace):
    ws = workspace(single=True)
    tid = ws.bd("app", "create", "Worker task")["id"]
    ws.orch("ask", "--blocks", tid, "--question", "Q?", "--answerer", "opus", "--db", "app")
    ws.orch("run", "--once")
    files = _answer_files(ws, "app")
    assert files
    for f in files:
        by = json.loads(f.read_text(encoding="utf-8"))["answered_by"]
        assert by == "architect"
        assert "system" not in by


@pytest.mark.e2e
def test_req60_c_multi_repo_system_answer_decision_has_system_arch_role(workspace):
    ws = workspace()
    ws.orch("plan", "Users can delete their account")
    ws.orch("run", "--once")
    found = _decisions(ws, "sys")
    assert found
    assert all("role:system-arch" in x["labels"] for x in found)
