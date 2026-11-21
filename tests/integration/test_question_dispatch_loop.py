"""The loop never starts a work role on a question ticket (beads-orch-uybjp.6), fake bd and agent."""

from __future__ import annotations

import json

DB = "csaf-toolkit"


def test_question_with_a_work_role_is_not_started_by_the_loop(workspace, tmp_path, monkeypatch):
    ws = workspace()
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    # The question is created first, so it is the first candidate a pass without the guard takes.
    question = ws.bd(DB, "create", "Question", "-t", "task", "-l", "role:impl-simple")["id"]
    ws.bd(DB, "label", "add", question, "question")
    control = ws.bd(DB, "create", "Control", "-t", "task", "-l", "role:impl-simple")["id"]
    ws.orch("run", "--once")
    calls = [json.loads(x)["argv"] for x in log.read_text(encoding="utf-8").splitlines()]
    assert ["update", control, "--claim"] in calls
    assert ["update", question, "--claim"] not in calls
    issue = ws.issues(DB)[question]
    assert issue["status"] == "open" and "orch" not in issue.get("metadata", {})
