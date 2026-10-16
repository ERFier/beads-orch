from __future__ import annotations

import json

import pytest

from tests.integration.test_single_repo_kinds import RESULT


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
