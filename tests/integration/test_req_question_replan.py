"""The third question on a work ticket routes it to a replan (ADR-0033, Decisions 5 and 6)."""

from __future__ import annotations

import json
import re

import pytest

from beads_orch.app.kinds import common as kinds
from beads_orch.app.loop import housekeeping
from beads_orch.platform.config import C
from beads_orch.store.state import QUESTION_ROUTE_AT, load_state
from tests.e2e.test_flow import _state_ticket
from tests.integration.test_agentcli import run_agentcli
from tests.integration.test_req_question_triage import HEADER, TRIAGE

pytestmark = pytest.mark.component("dispatch")

DB = "csaf-toolkit"
SPY = """
import json
from beads_orch.platform import hooks


@hooks.on("notify")
def record(*args, **kw):
    with open({path!r}, "a") as f:
        f.write(json.dumps({{"title": kw["title"], "text": kw["text"]}}) + "\\n")
"""


@pytest.fixture
def env(workspace, tmp_path):
    ws = workspace(plugin_files=["plugins/spy.py"])
    (ws.sys / "plugins").mkdir()
    ws.sent = tmp_path / "sent"
    (ws.sys / "plugins" / "spy.py").write_text(SPY.format(path=str(ws.sent)), encoding="utf-8")
    return ws


def sent(ws):
    if not ws.sent.exists():
        return []
    rows = [json.loads(x) for x in ws.sent.read_text().splitlines()]
    return [r["text"] for r in rows if r["title"] == "New question for you"]


def ticket(ws, answerer):
    return ws.bd(
        DB, "create", "Work", "-t", "task", "-l", "role:impl-simple", "-d",
        f"FAKE_ASK: {answerer}", "--metadata", '{"test": "true"}',
    )["id"]  # fmt: skip


def role(ws, tid):
    return next(x[5:] for x in ws.issues(DB)[tid]["labels"] if x.startswith("role:"))


def questions(ws):
    return [
        json.loads(p.read_text())
        for p in sorted((ws.sys / ".orchestra" / "questions").glob("*.json"))
    ]


def ask_and_answer(ws, rounds, answer_last=False):
    """One pass per question, each answered by a human (the last one only on request)."""
    for n in range(rounds):
        ws.orch("run", "--once")
        if answer_last or n < rounds - 1:
            for q in [q for q in questions(ws) if not q.get("answer")]:
                ws.orch("answer", q["id"], "A")


def test_third_human_question_routes_to_replan(env):
    ws = env
    tid = ws.bd(
        DB, "create", "Work", "-t", "task", "-l", "role:impl-simple", "-d",
        f"FAKE_ASK: human\nFAKE_HOOK: {ws.sys / 'hook.py'}", "--metadata", '{"test": "true"}',
    )["id"]  # fmt: skip
    log = ws.sys / "prompts.jsonl"
    (ws.sys / "hook.py").write_text(
        f"import json\nopen({str(log)!r}, 'a').write(json.dumps(p) + '\\n')\n", encoding="utf-8"
    )
    ask_and_answer(ws, QUESTION_ROUTE_AT)
    qs = questions(ws)[:3]
    assert [q["answered_by"] for q in qs] == ["human", "human", "orch"]
    assert qs[2]["answer"] == "routed to replan: question 3 on this ticket"
    assert not qs[2]["notify_deferred"]
    # question 4 is the replanned ticket's first question and is notified at once
    texts = "\n".join(sent(ws))
    assert [f"Question {n}?" in texts for n in (1, 2, 3, 4)] == [True, True, False, True]
    st = _state_ticket(ws, DB, tid)
    assert "Routed to replan: question 3 on this ticket" in st["history"]
    assert st["replans"] == 1 and st["questions_at_replan"] == 3
    replan = [p for p in map(json.loads, log.read_text().splitlines()) if "failed repeatedly" in p]
    assert len(replan) == 1 and all(f"Question {n}?" in replan[0] for n in (1, 2, 3))


def test_replan_limit_reached_notifies_once(env):
    ws = env
    tid = ticket(ws, "human")
    ask_and_answer(ws, QUESTION_ROUTE_AT - 1, answer_last=True)
    f = ws.sys / ".orchestra" / "state.json"
    data = json.loads(f.read_text())
    data["tickets"][f"{DB}:{tid}"]["replans"] = 1
    f.write_text(json.dumps(data))
    ws.orch("run", "--once")
    assert role(ws, tid) == "impl-simple"
    assert [bool(q.get("answer")) for q in questions(ws)] == [True, True, False]
    assert len(sent(ws)) == 3
    ws.orch("run", "--once")
    assert len(sent(ws)) == 3


def test_second_question_is_notified_at_once(env):
    ws = env
    tid = ticket(ws, "human")
    ask_and_answer(ws, QUESTION_ROUTE_AT - 1)
    assert len(sent(ws)) == 2
    assert role(ws, tid) == "impl-simple"
    assert not any(q.get("notify_deferred") for q in questions(ws))


def test_questions_to_an_agent_answerer_are_not_routed(env, tmp_path, monkeypatch):
    ws = env
    tid = ticket(ws, "opus")
    for n in range(QUESTION_ROUTE_AT):
        data = json.dumps({"question": f"Opus {n}?", "option": ["A=x"]}).encode()
        r = run_agentcli(
            tmp_path, "ask", "--blocks", tid, "--answerer", "opus",
            data=data, config=ws.sys / "orch.toml",
        )  # fmt: skip
        assert r.returncode == 0, r.stderr
    C.__init__()
    C.load(ws.sys / "orch.toml")
    monkeypatch.chdir(ws.sys)
    calls = []
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.notify_event", lambda name, text, **k: calls.append(text)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.notify_event", lambda name, text, **k: calls.append(text)
    )
    s = load_state()
    item = ws.bd(DB, "show", tid)[0]
    assert not kinds.route_questions(DB, item, "impl-simple", C.roles["impl-simple"], s)
    assert role(ws, tid) == "impl-simple" and calls == [] and sent(ws) == []
    assert not any(q.get("notify_deferred") for q in questions(ws))


def test_deferred_question_of_an_interrupted_run_is_notified_once(env, monkeypatch):
    ws = env
    tid = ticket(ws, "human")
    ask_and_answer(ws, QUESTION_ROUTE_AT - 1, answer_last=True)
    qfile = next(iter(sorted((ws.sys / ".orchestra" / "questions").glob("*.json"))))
    q = json.loads(qfile.read_text())
    q.update(id="deferred-1", answer=None, notify_deferred=True, blocks=tid)
    (qfile.parent / f"{DB}__deferred-1.json").write_text(json.dumps(q))
    C.__init__()
    C.load(ws.sys / "orch.toml")
    monkeypatch.chdir(ws.sys)
    calls = []
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.notify_event", lambda name, text, **k: calls.append(text)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.notify_event", lambda name, text, **k: calls.append(text)
    )
    s = load_state()
    housekeeping.notify_human_tasks(s, {})
    housekeeping.notify_human_tasks(s, {})
    assert len(calls) == 1 and "deferred-1" in calls[0]
    assert not json.loads((qfile.parent / f"{DB}__deferred-1.json").read_text())["notify_deferred"]


def test_req14_e_cmd_ask_reads_state_only(env, tmp_path):
    ws = env
    tid = ticket(ws, "human")
    ws.orch("run", "--once")  # creates state.json
    state = ws.sys / ".orchestra" / "state.json"
    before = state.read_bytes()
    for n in range(QUESTION_ROUTE_AT):
        data = json.dumps({"question": f"Extra {n}?", "option": ["A=x"]}).encode()
        r = run_agentcli(
            tmp_path, "ask", "--blocks", tid, "--answerer", "human",
            data=data, config=ws.sys / "orch.toml",
        )  # fmt: skip
        assert r.returncode == 0, r.stderr
    assert state.read_bytes() == before
    assert role(ws, tid) == "impl-simple"
    assert any(q.get("notify_deferred") for q in questions(ws))


def ask_human(ws, tmp_path, tid, text):
    data = json.dumps({"question": text, "option": ["A=x"]}).encode()
    return run_agentcli(
        tmp_path, "ask", "--blocks", tid, "--answerer", "human",
        data=data, config=ws.sys / "orch.toml",
    )  # fmt: skip


def route(ws, tid, monkeypatch):
    """Load the workspace in process, spy on notify, return (calls, route_questions caller)."""
    C.__init__()
    C.load(ws.sys / "orch.toml")
    monkeypatch.chdir(ws.sys)
    calls = []
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.notify_event", lambda name, text, **k: calls.append(text)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.notify_event", lambda name, text, **k: calls.append(text)
    )
    s = load_state()
    item = ws.bd(DB, "show", tid)[0]

    def go(entry=None):
        if entry:
            s["tickets"].setdefault(f"{DB}:{tid}", {}).update(entry)
        return kinds.route_questions(DB, item, "impl-simple", C.roles["impl-simple"], s), s

    return calls, go


@pytest.mark.parametrize("broken", ["directory", "invalid-json"])
def test_req14_e_unreadable_state_still_creates_the_question(env, tmp_path, broken):
    ws = env
    tid = ticket(ws, "human")
    state = ws.sys / ".orchestra" / "state.json"
    state.parent.mkdir(exist_ok=True)
    if broken == "directory":
        state.mkdir()
    else:
        state.write_text("{not json", encoding="utf-8")
    r = ask_human(ws, tmp_path, tid, "Unreadable?")
    assert r.returncode == 0, r.stderr
    assert b"Traceback" not in r.stderr
    (q,) = questions(ws)
    assert q["question"] == "Unreadable?" and not q.get("notify_deferred")
    assert len(sent(ws)) == 1


def test_req14_e_stale_questions_at_replan_above_the_total_is_not_routed(
    env, tmp_path, monkeypatch
):
    ws = env
    tid = ticket(ws, "human")
    for n in range(QUESTION_ROUTE_AT):
        assert ask_human(ws, tmp_path, tid, f"Q{n}?").returncode == 0
    calls, go = route(ws, tid, monkeypatch)
    routed, s = go(entry={"questions_at_replan": 99})
    assert routed is False
    assert role(ws, tid) == "impl-simple"
    st = s["tickets"][f"{DB}:{tid}"]
    assert not st.get("replans") and st["questions_at_replan"] == 99
    assert len(calls) == 1
    assert not any(q.get("answer") for q in questions(ws))


def test_req14_e_escalate_chain_loop_without_replan_role_notifies_once(env, tmp_path, monkeypatch):
    ws = env
    tid = ticket(ws, "human")
    for n in range(QUESTION_ROUTE_AT):
        assert ask_human(ws, tmp_path, tid, f"Q{n}?").returncode == 0
    assert sum(1 for q in questions(ws) if q.get("notify_deferred")) == 1
    calls, go = route(ws, tid, monkeypatch)
    monkeypatch.setitem(C.roles["impl-simple"], "escalate_to", "loop-a")
    monkeypatch.setitem(C.roles, "loop-a", {"kind": "work", "escalate_to": "loop-b"})
    monkeypatch.setitem(C.roles, "loop-b", {"kind": "work", "escalate_to": "loop-a"})
    for _ in range(2):
        routed, s = go()
        assert routed is False
    assert role(ws, tid) == "impl-simple"
    assert len(calls) == 1 and "Q2?" in calls[0]
    assert not any(q.get("answer") for q in questions(ws))
    assert not any(q.get("notify_deferred") for q in questions(ws))


def test_req14_e_replayed_question_keeps_the_deferral_and_makes_no_ticket(env, tmp_path):
    ws = env
    tid = ticket(ws, "human")
    for n in range(QUESTION_ROUTE_AT - 1):
        assert ask_human(ws, tmp_path, tid, f"Q{n}?").returncode == 0
    first = ask_human(ws, tmp_path, tid, "Replay?")
    n_tickets = len(ws.issues(DB))
    again = ask_human(ws, tmp_path, tid, "Replay?")
    assert first.returncode == again.returncode == 0
    stamp = re.compile(rb"^\[orch \d\d:\d\d:\d\d\] ", re.MULTILINE)
    assert stamp.sub(b"", first.stdout) == stamp.sub(b"", again.stdout)
    assert len(ws.issues(DB)) == n_tickets
    qs = [q for q in questions(ws) if q["question"] == "Replay?"]
    assert len(qs) == 1 and qs[0]["notify_deferred"] is True
    assert len(sent(ws)) == QUESTION_ROUTE_AT - 1


def enable_triage(ws):
    ws.config = ws.sys / "orch.toml"
    text = ws.config.read_text(encoding="utf-8")
    ws.config.write_text(text.replace(HEADER, HEADER + TRIAGE, 1), encoding="utf-8")


def test_replan_limit_reached_with_triage_goes_to_the_triage_role(env):
    ws = env
    hook = ws.sys / "stop.py"  # the fake stops asking once three questions are answered
    hook.write_text(
        "import re\nif len(re.findall(r'^- \\[\\S+, answered', p, re.M)) >= 3: EXIT = 0\n",
        encoding="utf-8",
    )
    tid = ws.bd(
        DB, "create", "Work", "-t", "task", "-l", "role:impl-simple", "-d",
        f"FAKE_ASK: human\nFAKE_HOOK: {hook}", "--metadata", '{"test": "true"}',
    )["id"]  # fmt: skip
    ask_and_answer(ws, QUESTION_ROUTE_AT - 1, answer_last=True)
    f = ws.sys / ".orchestra" / "state.json"
    data = json.loads(f.read_text())
    data["tickets"][f"{DB}:{tid}"]["replans"] = 1
    f.write_text(json.dumps(data))
    enable_triage(ws)
    out = ws.orch("run", "--once")
    third = questions(ws)[2]
    assert f"{third['id']}: question for the human on {tid} triaged to answer-opus" in out
    st = _state_ticket(ws, DB, tid)  # not routed (the stopped fake only fails attempts)
    assert st["replans"] == 1 and "Routed to replan: question 3 on this ticket" not in st["history"]
    assert third["answer"] != "routed to replan: question 3 on this ticket"
    labels = ws.issues(DB)[third["id"]]["labels"]
    assert "role:answer-opus" in labels and "answer:human" not in labels
    assert third["triage_role"] == "answer-opus" and not third["notify_deferred"]
    assert len(sent(ws)) == QUESTION_ROUTE_AT - 1


def test_route_questions_triages_the_deferred_question_when_the_limit_refuses(
    env, tmp_path, monkeypatch
):
    ws = env
    enable_triage(ws)
    tid = ticket(ws, "human")
    for n in range(QUESTION_ROUTE_AT - 1):
        assert ask_human(ws, tmp_path, tid, f"Q{n}?").returncode == 0
        for q in [q for q in questions(ws) if not q.get("answer")]:
            ws.orch("answer", q["id"], "A")
    assert ask_human(ws, tmp_path, tid, "Q2?").returncode == 0
    calls, go = route(ws, tid, monkeypatch)
    routed, s = go(entry={"replans": 1})
    assert routed is False and role(ws, tid) == "impl-simple" and calls == []
    third = questions(ws)[2]
    labels = ws.issues(DB)[third["id"]]["labels"]
    assert "role:answer-opus" in labels and "answer:human" not in labels
    assert third["triage_role"] == "answer-opus" and not third["notify_deferred"]
    assert not third.get("answer") and sent(ws) == []


def test_deferred_triage_question_of_an_interrupted_run_is_triaged_once(env, tmp_path, monkeypatch):
    ws = env
    enable_triage(ws)
    tid = ticket(ws, "human")
    for n in range(QUESTION_ROUTE_AT - 1):
        assert ask_human(ws, tmp_path, tid, f"Q{n}?").returncode == 0
        for q in [q for q in questions(ws) if not q.get("answer")]:
            ws.orch("answer", q["id"], "A")
    assert ask_human(ws, tmp_path, tid, "Q2?").returncode == 0
    (third,) = [q for q in questions(ws) if not q.get("answer")]
    assert third["answerer"] == "human" and third["notify_deferred"] is True
    C.__init__()
    C.load(ws.sys / "orch.toml")
    monkeypatch.chdir(ws.sys)
    calls = []
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.notify_event", lambda name, text, **k: calls.append(text)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.notify_event", lambda name, text, **k: calls.append(text)
    )
    s = load_state()
    housekeeping.notify_human_tasks(s, {})
    labels = ws.issues(DB)[third["id"]]["labels"]
    assert "role:answer-opus" in labels and "answer:human" not in labels
    q = next(q for q in questions(ws) if q["id"] == third["id"])
    assert q["answerer"] == "opus" and q["asked_for"] == "human" and not q["notify_deferred"]
    housekeeping.notify_human_tasks(s, {})
    assert calls == [] and sent(ws) == []
    assert ws.issues(DB)[third["id"]]["labels"] == labels
