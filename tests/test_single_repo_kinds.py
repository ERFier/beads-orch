from __future__ import annotations

import json

import pytest

from beads_orch import kinds
from beads_orch.config import C

RESULT = b'{"status": "done", "summary": "s", "new_mitigations": [{"id": "REQ-1", "measure": "m"}]}'
THREATS = {"new_threats": [{"threat": "x", "system": True}, {"threat": "y"}]}


def _load(ws):
    C.__init__()
    C.load(ws.sys / "orch.toml")


def _threats(ws, repo):
    return [x for x in ws.issues(repo).values() if x["title"].startswith("Update threat model:")]


def test_single_repo_system_threat_stays_in_own_repo(workspace):
    ws = workspace(single=True)
    _load(ws)
    kinds._file_new_threats("app", "r1", "t1", {"priority": 2}, THREATS)
    found = _threats(ws, "app")
    assert len(found) == 2
    for x in found:
        assert "role:security-arch" in x["labels"]
        assert "role:system-security-arch" not in x["labels"]


def test_multi_repo_system_threat_goes_to_system(workspace):
    ws = workspace()
    _load(ws)
    kinds._file_new_threats("csaf-toolkit", "r1", "t1", {"priority": 2}, THREATS)
    in_sys = _threats(ws, "sys")
    in_repo = _threats(ws, "csaf-toolkit")
    assert len(in_sys) == 1 and "role:system-security-arch" in in_sys[0]["labels"]
    assert len(in_repo) == 1 and "role:security-arch" in in_repo[0]["labels"]


@pytest.mark.e2e
def test_single_repo_mitigations_get_repo_plan_role(workspace, tmp_path):
    ws = workspace(single=True)
    hook = tmp_path / "hook.py"
    hook.write_text("open('.orch-result.json', 'wb').write(" + repr(RESULT) + ")\nEXIT = 0\n")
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


@pytest.mark.e2e
def test_single_repo_answer_is_attributed_to_architect(workspace):
    ws = workspace(single=True)
    tid = ws.bd("app", "create", "Worker task")["id"]
    ws.orch("ask", "--blocks", tid, "--question", "Q?", "--answerer", "opus", "--db", "app")
    ws.orch("run", "--once")
    files = list((ws.sys / ".orchestra" / "questions").glob("app__*.json"))
    assert files
    assert all(
        json.loads(f.read_text(encoding="utf-8"))["answered_by"] == "architect" for f in files
    )
