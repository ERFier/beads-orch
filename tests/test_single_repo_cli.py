from __future__ import annotations

import json

import pytest


def _labels(ws, repo):
    return [x["labels"] for x in ws.issues(repo).values()]


@pytest.mark.e2e
def test_plan_in_single_repo_is_labelled_plan(workspace):
    ws = workspace(single=True)
    ws.orch("plan", "X")
    labels = _labels(ws, "app")
    assert len(labels) == 1
    assert "role:plan" in labels[0]
    assert not any("role:system-plan" in x for x in labels)


@pytest.mark.e2e
@pytest.mark.parametrize("answerer", ["system", "opus"])
def test_ask_in_single_repo_creates_one_opus_question(workspace, answerer):
    ws = workspace(single=True)
    tid = ws.bd("app", "create", "Worker task")["id"]
    ws.orch("ask", "--blocks", tid, "--question", "Q?", "--answerer", answerer, "--db", "app")
    questions = [x for x in ws.issues("app").values() if "question" in x["labels"]]
    assert len(questions) == 1
    assert "role:answer-opus" in questions[0]["labels"]
    for labels in _labels(ws, "app"):
        assert "role:answer-system" not in labels
        assert "answer:system" not in labels
    files = list((ws.sys / ".orchestra" / "questions").glob("app__*.json"))
    assert len(files) == 1
    assert json.loads(files[0].read_text(encoding="utf-8"))["mirror"] is None


@pytest.mark.e2e
def test_plan_in_multi_repo_is_labelled_system_plan(workspace):
    ws = workspace()
    ws.orch("plan", "X")
    assert any("role:system-plan" in x for x in _labels(ws, "sys"))
