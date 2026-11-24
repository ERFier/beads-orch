"""A triaged question runs through the answer role, escalates or is reused (question-triage 4.2)."""

from __future__ import annotations

import json

import pytest

from tests.integration.test_req_question_replan import enable_triage
from tests.integration.test_req_question_triage import (
    DB,
    ask,
    make_env,
    qfile,
    qid_of,
    sent,
)

pytestmark = pytest.mark.component("tracker")


@pytest.fixture
def env(workspace, tmp_path):
    return make_env(workspace, tmp_path)


def make(ws, description):
    return ws.bd(
        DB,
        "create",
        "Work",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        description,
        "--metadata",
        '{"test": "true"}',
    )["id"]


def all_questions(ws):
    return [json.loads(p.read_text()) for p in sorted((ws.sys / ".orchestra/questions").glob("*"))]


def notices(ws):
    return [m["text"] for m in sent(ws) if m["title"] == "New question for you"]


def test_req214_triaged_question_is_answered_with_its_context(env):
    ws = env
    hook = ws.sys / "hook.py"
    log = ws.sys / "prompts.jsonl"
    hook.write_text(
        f"import json\nopen({str(log)!r}, 'a').write(json.dumps(p) + '\\n')\n", encoding="utf-8"
    )
    tid = make(ws, f"FAKE_HOOK: {hook}")
    first = qid_of(ask(ws, tid, "Is pytest installed?"))
    ws.orch("answer", first, "A")
    second = qid_of(ask(ws, tid, "May this ticket change tests/affected.py?"))
    out = ws.orch("run", "--once")
    assert f"{second} answered (architect)" in out
    q = qfile(ws, second)
    assert q["answered_by"] == "architect" and q["triage_role"] == "answer-opus"
    assert notices(ws) == []
    assert f"{tid}: ready to merge" in out  # the blocked ticket was dispatched again
    prompts = [p for p in map(json.loads, log.read_text().splitlines()) if "You answer" in p]
    assert len(prompts) == 1
    assert "Asked for: human (triaged to answer-opus)" in prompts[0]
    assert "## Answered questions" in prompts[0] and "Is pytest installed?" in prompts[0]


def test_req214_escalation_notifies_once_with_the_reason(env):
    ws = env
    tid = make(ws, "FAKE_ANSWER_ESCALATE")
    qid = qid_of(ask(ws, tid, "Which output format?"))
    out = ws.orch("run", "--once")
    assert f"{qid}: triage escalated to the human: fake escalation" in out
    labels = ws.issues(DB)[qid]["labels"]
    assert "answer:human" in labels and "role:answer-opus" not in labels
    assert len(notices(ws)) == 1 and "fake escalation" in notices(ws)[0]
    q = qfile(ws, qid)
    assert q["answerer"] == "human" and q["asked_for"] == "human" and not q.get("answer")
    ws.orch("run", "--once")
    assert len(notices(ws)) == 1


def test_req215_b_repeat_is_reused_within_the_run_then_goes_to_triage(workspace, tmp_path):
    ws = make_env(workspace, tmp_path, triage=False)
    tid = make(ws, "FAKE_ASK_SAME: human")
    ws.orch("run", "--once")
    (first,) = all_questions(ws)
    assert first["question"] == "Same question?" and first["answerer"] == "human"
    ws.orch("answer", first["id"], "A")
    enable_triage(ws)
    out = ws.orch("run", "--once")
    assert "no result file" not in out and "waiting for an answer" not in out
    (second,) = [q for q in all_questions(ws) if q.get("reused_from")]
    assert second["reused_from"] == first["id"] and second["answered_by"] == "orch"
    assert f"{tid}: ready to merge" in out  # the run went on and finished with a result
    third = qid_of(ask(ws, tid, "Same question?"))
    assert qfile(ws, third)["notify_deferred"] is True
    out = ws.orch("run", "--once")
    assert f"{third}: question for the human on {tid} triaged to answer-opus" in out
    q = qfile(ws, third)
    assert "reused_from" not in q and q["triage_role"] == "answer-opus"
    assert len(notices(ws)) == 1
