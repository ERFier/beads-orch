"""orch-agent ask for a triage role: triage, literal repeat, replay (question-triage 4.1)."""

from __future__ import annotations

import json

import pytest

from tests.integration.test_agentcli import run_agentcli

DB = "csaf-toolkit"
SPY = """
import json
from beads_orch import hooks


@hooks.on("notify")
def record(*args, **kw):
    with open({path!r}, "a") as f:
        f.write(json.dumps({{"title": kw["title"], "text": kw["text"]}}) + "\\n")
"""
HEADER = "[roles.impl-simple]\n"
TRIAGE = 'question_triage = "answer-opus"\n'


def make_env(workspace, tmp_path, triage=True):
    ws = workspace(plugin_files=["plugins/spy.py"])
    (ws.sys / "plugins").mkdir()
    ws.sent = tmp_path / "sent"
    (ws.sys / "plugins" / "spy.py").write_text(SPY.format(path=str(ws.sent)), encoding="utf-8")
    ws.config = ws.sys / "orch.toml"
    if triage:
        text = ws.config.read_text(encoding="utf-8")
        assert HEADER in text
        ws.config.write_text(text.replace(HEADER, HEADER + TRIAGE, 1), encoding="utf-8")
    return ws


def sent(ws):
    if not ws.sent.exists():
        return []
    return [json.loads(x) for x in ws.sent.read_text().splitlines()]


def ticket(ws, role="impl-simple"):
    return ws.bd(DB, "create", "Work", "-t", "task", "-l", f"role:{role}", "-d", "TEST: true")["id"]


def ask(ws, tid, question="May this ticket also change tests/affected.py?", who="human"):
    return run_agentcli(
        ws.sys, "ask", "--blocks", tid, "--question", question, "--option", "A=yes",
        "--answerer", who, config=ws.config,
    )  # fmt: skip


def qfile(ws, qid):
    return json.loads((ws.sys / ".orchestra" / "questions" / f"{DB}__{qid}.json").read_text())


def qid_of(r):
    return r.stdout.decode().split("Question ")[1].split()[0]


@pytest.fixture
def env(workspace, tmp_path):
    return make_env(workspace, tmp_path)


def test_req213_environment_question_is_triaged(env):
    ws = env
    tid = ticket(ws)
    r = ask(ws, tid)
    assert r.returncode == 0, r.stderr
    qid = qid_of(r)
    assert "Stop working now" in r.stdout.decode()
    labels = ws.issues(DB)[qid]["labels"]
    assert "role:answer-opus" in labels and "answer:human" not in labels
    assert sent(ws) == []
    out = r.stdout.decode()
    assert f"{qid}: question for the human on {tid} triaged to answer-opus" in out
    q = qfile(ws, qid)
    assert (q["asked_for"], q["triage_role"], q["answerer"]) == ("human", "answer-opus", "opus")


def test_req213_role_without_triage_notifies_the_human(env):
    ws = env
    tid = ticket(ws, "arch")
    qid = qid_of(ask(ws, tid))
    assert "answer:human" in ws.issues(DB)[qid]["labels"]
    assert [m["title"] for m in sent(ws)] == ["New question for you"]
    q = qfile(ws, qid)
    assert q["asked_for"] == "human" and "triage_role" not in q


def test_req213_config_without_the_key_is_unchanged(workspace, tmp_path):
    ws = make_env(workspace, tmp_path, triage=False)
    tid = ticket(ws)
    qid = qid_of(ask(ws, tid))
    labels = ws.issues(DB)[qid]["labels"]
    assert "answer:human" in labels and "role:answer-opus" not in labels
    assert [m["title"] for m in sent(ws)] == ["New question for you"]
    assert "triage_role" not in qfile(ws, qid)


def test_req215_same_question_again_reuses_the_answer(env):
    ws = env
    tid = ticket(ws)
    q1 = qid_of(ask(ws, tid))
    ws.orch("answer", q1, "A")
    r = ask(ws, tid, "may this ticket also change tests/affected.py")
    out = r.stdout.decode()
    assert r.returncode == 0, r.stderr
    q2 = qid_of(r)
    assert f"repeats {q1}" in out and "A) yes" in out and "Continue with this answer" in out
    assert "Stop working now" not in out
    q = qfile(ws, q2)
    assert q["reused_from"] == q1 and q["answered_by"] == "orch" and q1 in q["answer"]
    assert "A) yes" in q["answer"]
    assert sent(ws) == []
    assert q2 not in ws.issues(DB)[tid]["deps"]
    # a third ask is not answered from q1 again; as the ticket's third question it is deferred
    q3 = qfile(ws, qid_of(ask(ws, tid)))
    assert "reused_from" not in q3
    assert (q3["answerer"], q3["triage_role"], q3["notify_deferred"]) == (
        "human",
        "answer-opus",
        True,
    )


def test_req215_similar_question_is_not_reused(env):
    ws = env
    tid = ticket(ws)
    ws.orch("answer", qid_of(ask(ws, tid, "May I edit a.py?")), "A")
    q2 = qid_of(ask(ws, tid, "May I edit b.py?"))
    assert "reused_from" not in qfile(ws, q2)


def test_req215_answer_from_orch_is_not_reused(env):
    ws = env
    tid = ticket(ws)
    q1 = qid_of(ask(ws, tid))
    f = ws.sys / ".orchestra" / "questions" / f"{DB}__{q1}.json"
    q = json.loads(f.read_text())
    q.update(answer="routed to replan: question 3 on this ticket", answered_by="orch")
    f.write_text(json.dumps(q))
    q2 = qid_of(ask(ws, tid))
    assert "reused_from" not in qfile(ws, q2)


def test_req215_role_without_triage_never_reuses(env):
    ws = env
    tid = ticket(ws, "arch")
    ws.orch("answer", qid_of(ask(ws, tid)), "A")
    r = ask(ws, tid)
    assert "Stop working now" in r.stdout.decode()
    assert "reused_from" not in qfile(ws, qid_of(r))


def test_req216_replay_after_triage_reuses_the_question(env):
    ws = env
    tid = ticket(ws)
    first = ask(ws, tid)
    second = ask(ws, tid)
    assert qid_of(second) == qid_of(first)
    assert len([x for x in ws.issues(DB).values() if "question" in x["labels"]]) == 1


def test_req216_replay_after_escalation_by_hand(env):
    ws = env
    tid = ticket(ws)
    first = ask(ws, tid, who="opus")
    qid = qid_of(first)
    f = ws.sys / ".orchestra" / "questions" / f"{DB}__{qid}.json"
    q = json.loads(f.read_text())
    q["answerer"] = "human"
    f.write_text(json.dumps(q))
    assert qid_of(ask(ws, tid, who="opus")) == qid
    # an old question file without asked_for compares the recorded answerer
    del q["asked_for"]
    f.write_text(json.dumps(q))
    assert qid_of(ask(ws, tid, who="human")) == qid
    assert len([x for x in ws.issues(DB).values() if "question" in x["labels"]]) == 1
