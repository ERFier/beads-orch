"""A limit stop goes through the question-triage role before needs-human (needs-human-triage 4.1)."""

from __future__ import annotations

import json

import pytest

from beads_orch.adapters.beads import BeadsTracker
from beads_orch.app import state_text
from beads_orch.app.questions import LegacyQuestionEffects
from beads_orch.platform.config import C
from beads_orch.services.questions import QuestionRouter, QuestionSettings
from beads_orch.store.questions import FileQuestions
from tests.integration.test_req_question_triage import DB, ask, make_env, qfile, qid_of, sent

pytestmark = pytest.mark.component("tracker")

TRIAGE = 'question_triage = "answer-opus"\nneeds_human_triage = true\n'
OLD_TRIAGE = 'question_triage = "answer-opus"\n'


def _router():
    """The router over the question folder; counting reads no configuration."""
    return QuestionRouter(
        FileQuestions(), BeadsTracker, LegacyQuestionEffects(), QuestionSettings()
    )


@pytest.fixture
def env(workspace, tmp_path):
    return make_env(workspace, tmp_path, triage=False)


def enable(ws, *roles, text=TRIAGE):
    ws.config = ws.sys / "orch.toml"
    toml = ws.config.read_text(encoding="utf-8")
    for r in roles:
        head = f"[roles.{r}]\n"
        assert head in toml
        toml = toml.replace(head, head + text, 1)
    ws.config.write_text(toml, encoding="utf-8")


def make(ws, role, description="", test="true"):
    args = ["-d", description] if description else []
    meta = json.dumps({"test": test})
    return ws.bd(
        DB, "create", "Work", "-t", "task", "-l", f"role:{role}", *args, "--metadata", meta
    )["id"]


def questions(ws):
    d = ws.sys / ".orchestra" / "questions"
    return [json.loads(p.read_text()) for p in sorted(d.glob("*.json"))] if d.exists() else []


def stops(ws, cause=None):
    return [q for q in questions(ws) if q.get("stop") and cause in (None, q["stop"])]


def state(ws, tid):
    data = json.loads((ws.sys / ".orchestra" / "state.json").read_text())
    return data["tickets"].get(f"{DB}:{tid}", {})


def set_state(ws, tid, **kw):
    f = ws.sys / ".orchestra" / "state.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    data = {"tickets": {}, "index": {}}
    entry = {
        "attempts": 0, "review_rounds": 0, "sendbacks": 0, "replans": 0,
        "history": [], "findings": None, "branch": None,
    }  # fmt: skip
    data["tickets"][f"{DB}:{tid}"] = {**entry, **kw}
    data["index"][tid] = DB
    f.write_text(json.dumps(data))


def run(ws):
    """One pass of orch run --once; it drains the whole chain of dispatches."""
    return ws.orch("run", "--once")


def labels(ws, tid):
    return ws.issues(DB)[tid]["labels"]


def titles(ws):
    return [m["title"] for m in sent(ws)]


HOOK = """
import json, os, re, subprocess
if "You answer" in p:
    blocked = re.search(r"blocks (\\S+)\\)", p).group(1)
    shown = json.loads(subprocess.run(["bd", "show", blocked, "--json"], capture_output=True,
                                      text=True).stdout)
    shown = shown[0] if isinstance(shown, list) else shown
    qdir = {qdir!r}
    snap = {{
        "prompt": p,
        "labels": shown["labels"],
        "status": shown["status"],
        "questions": [json.load(open(os.path.join(qdir, f))) for f in sorted(os.listdir(qdir))],
        "sent": open({sent!r}).read() if os.path.exists({sent!r}) else "",
    }}
    open({log!r}, "a").write(json.dumps(snap) + "\\n")
    mode = {mode!r}
    if mode == "answer":
        out = {{"status": "done", "option": "A", "answer": "per ADR-0001", "general": True,
                "escalate": False}}
    elif mode == "escalate":
        out = {{"status": "done", "escalate": True, "reason": "fake escalation"}}
    elif mode == "evil":
        out = {{"status": "done", "escalate": True,
                "reason": "bad\\x1b[2J" + "x" * 300 + "\\nsecond\\r"}}
    if mode != "none":
        subprocess.run(orch + ["result"], input=json.dumps(out), text=True, check=True)
    EXIT = 0
"""


def hook(ws, mode="answer"):
    """A FAKE_HOOK that snapshots the answer run and answers it as `mode` (answer, escalate, none)."""
    path, log = ws.sys / "hook.py", ws.sys / "answers.jsonl"
    qdir = ws.sys / ".orchestra" / "questions"
    path.write_text(HOOK.format(qdir=str(qdir), sent=str(ws.sent), log=str(log), mode=mode))
    return f"FAKE_HOOK: {path}\n"


def snaps(ws):
    log = ws.sys / "answers.jsonl"
    return [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []


def write_question(ws, qid, tid, stop, answered, **extra):
    d = ws.sys / ".orchestra" / "questions"
    d.mkdir(parents=True, exist_ok=True)
    q = {
        "id": qid, "db": DB, "blocks": tid, "question": "q", "context": "", "options": {},
        "suggest": "", "answerer": "opus", "asked_for": "human", "triage_role": "answer-opus",
        "stop": stop, "asked_at": "2026-01-01 00:00", "answer": None, "mirror": None,
    }  # fmt: skip
    if answered:
        q.update(answer="A", answered_by="architect")
    q.update(extra)
    (d / f"{DB}__{qid}.json").write_text(json.dumps(q))


ATTEMPTS = "FAKE_FAIL_ALWAYS: unfinished"
REVIEW = "REVIEW: changes_requested"


@pytest.mark.req("REQ-280", "REQ-282")
@pytest.mark.parametrize("cause", ["attempts", "review-rounds"])
def test_req280_a_last_role_triages_the_stop_before_needs_human(env, cause):
    ws = env
    enable(ws, "test", "impl-complex")
    if cause == "attempts":
        why, role = "too many failed attempts", "test"
        tid = make(ws, role, hook(ws) + ATTEMPTS)
    else:
        why, role = "too many review rounds", "impl-complex"
        tid = make(ws, role, hook(ws) + REVIEW)
        set_state(ws, tid, replans=1)
    out = run(ws)
    snap = snaps(ws)[0]
    (q,) = [x for x in snap["questions"] if x["stop"] == cause]
    assert (q["asked_for"], q["triage_role"], q["blocks"], q["answerer"]) == (
        "human",
        "answer-opus",
        tid,
        "opus",
    )
    final = state(ws, tid)
    assert q["context"] and q["context"] in (
        "\n\n".join(final["history"][-2:]),
        final["findings"],
    )
    assert f"{tid}: {why}, triaged to answer-opus as {q['id']}" in out
    assert snap["status"] == "open" and "needs-human" not in snap["labels"]
    assert f"role:{role}" in snap["labels"] and snap["sent"] == ""
    assert "Before needs-human: " + cause + f" limit on {tid}" in snap["prompt"]
    assert "Asked for: human (triaged to answer-opus)" in snap["prompt"]
    prompt = snap["prompt"]
    assert "## Limit stops" in prompt
    marker = "Before needs-human: " + cause
    assert "  Context: " in prompt[prompt.index(marker) :]
    assert "role:answer-opus" in labels(ws, q["id"]) or qfile(ws, q["id"])["answer"]
    # the second stop of the same cause is not triaged again
    assert len(stops(ws, cause)) == 1 and "needs-human" in labels(ws, tid)
    assert f"(after triage {q['id']})" in out


@pytest.mark.req("REQ-280")
def test_req280_b_chain_not_used_up_has_no_question(env):
    ws = env
    enable(ws, "impl-simple")
    tid = make(ws, "impl-simple", ATTEMPTS)
    out = run(ws)
    assert "escalated impl-simple → impl-complex" in out
    assert "role:test" not in labels(ws, tid) and stops(ws) == []


@pytest.mark.req("REQ-280")
def test_req280_c_second_stop_of_the_same_cause(env):
    ws = env
    enable(ws, "test")
    tid = make(ws, "test", ATTEMPTS)
    write_question(ws, "csaf-earlier", tid, "attempts", answered=True)
    out = run(ws)
    assert "needs-human" in labels(ws, tid) and len(stops(ws)) == 1
    assert "too many failed attempts (after triage csaf-earlier)" in out
    assert titles(ws) == ["Ticket needs you"]


@pytest.mark.req("REQ-280")
def test_req280_d_other_cause_after_a_triaged_stop(env):
    ws = env
    enable(ws, "impl-complex")
    tid = make(ws, "impl-complex", hook(ws) + REVIEW)
    set_state(ws, tid, replans=1)
    write_question(ws, "csaf-earlier", tid, "attempts", answered=True)
    run(ws)
    (q,) = stops(ws, "review-rounds")
    assert q["id"] != "csaf-earlier" and "needs-human" not in snaps(ws)[0]["labels"]


@pytest.mark.req("REQ-279")
def test_req279_role_without_the_key_gets_needs_human_at_once(env):
    ws = env
    enable(ws, "test", text=OLD_TRIAGE)
    tid = make(ws, "test", ATTEMPTS)
    out = run(ws)
    assert "needs-human" in labels(ws, tid) and stops(ws) == []
    assert "needs human — too many failed attempts" in out and "triaged" not in out
    assert titles(ws) == ["Ticket needs you"]


@pytest.mark.req("REQ-281")
def test_req281_a_stop_cleared_by_the_answerer(env):
    ws = env
    enable(ws, "test")
    tid = make(ws, "test", hook(ws) + ATTEMPTS)
    C.load(ws.sys / "orch.toml")
    decisions = state_text.decisions_text(DB)
    out = run(ws)
    first = stops(ws)[0]
    assert first["answered_by"] == "architect" and first["general"] is False
    assert f"{tid}: triage answered the attempts stop ({first['id']}), attempts reset" in out
    snap = snaps(ws)[0]
    assert "decision" not in " ".join(snap["labels"]) and titles(ws) == ["Ticket needs you"]
    st = state(ws, tid)
    assert st["history"] and "Attempt with test" in st["history"][0]
    assert not (C.pending / f"{DB}.jsonl").exists() and state_text.pending_decisions(DB) == []
    assert state_text.decisions_text(DB) == decisions
    assert not [i for i in ws.issues(DB).values() if "Document decision" in i["title"]]


@pytest.mark.req("REQ-281")
@pytest.mark.parametrize("mode", ["escalate", "none"])
def test_req281_b_stop_escalated_or_failed_answer_run(env, mode):
    ws = env
    enable(ws, "impl-complex")
    tid = make(ws, "impl-complex", hook(ws, mode) + REVIEW)
    set_state(ws, tid, replans=1)
    out = run(ws)
    (q,) = stops(ws)
    reason = "fake escalation" if mode == "escalate" else "answer run failed"
    assert "needs-human" in labels(ws, tid)
    assert "answer:human" not in labels(ws, q["id"])
    assert q["answered_by"] == "orch" and q["answer"] == f"escalated to the human: {reason}"
    assert f"{q['id']}: triage escalated to the human: {reason}" in out
    assert titles(ws) == ["Ticket needs you"]
    assert "too many review rounds" in sent(ws)[0]["text"] and reason in sent(ws)[0]["text"]
    assert state(ws, tid)["review_rounds"] >= 1


@pytest.mark.req("REQ-281")
def test_req281_c_always_red_gate_with_needs_human_triage(env):
    ws = env
    enable(ws, "impl-complex")
    tid = make(ws, "impl-simple", hook(ws, "escalate"), test="false")
    run(ws)
    assert len(stops(ws)) == 1 and "needs-human" in labels(ws, tid)
    assert len(snaps(ws)) == 1 and titles(ws) == ["Ticket needs you"]


@pytest.mark.req("REQ-280")
@pytest.mark.parametrize("who", ["human", "opus"])
def test_req280_e_ask_by_an_agent_has_no_stop_and_is_counted(env, who, monkeypatch):
    ws = env
    tid = make(ws, "impl-simple")
    r = ask(ws, tid, who=who)
    assert r.returncode == 0, r.stderr
    q = qfile(ws, qid_of(r))
    assert "stop" not in q
    monkeypatch.setattr(C, "qdir", ws.sys / ".orchestra" / "questions", raising=False)
    assert _router().total(DB, tid) == 1


@pytest.mark.req("REQ-280")
def test_req280_f_unknown_stop_value_does_not_use_up_the_triage(env, monkeypatch):
    ws = env
    enable(ws, "test")
    tid = make(ws, "test", hook(ws) + ATTEMPTS)
    write_question(ws, "csaf-forged", tid, "other", answered=True)
    run(ws)
    assert len(stops(ws, "attempts")) == 1
    monkeypatch.setattr(C, "qdir", ws.sys / ".orchestra" / "questions", raising=False)
    assert _router().total(DB, tid) == 1  # only the "other" one; the real stop is not counted


NEEDS_HUMAN_SPY = """

@hooks.on("needs_human")
def record_needs_human(*args, **kw):
    with open({path!r}, "a") as f:
        f.write(json.dumps({{"why": kw["why"]}}) + "\\n")
"""


@pytest.mark.req("REQ-281")
def test_req281_d_escalation_keeps_the_full_reason_and_logs_200_characters(env, tmp_path):
    ws = env
    events = tmp_path / "needs-human"
    spy = ws.sys / "plugins" / "spy.py"
    spy.write_text(spy.read_text() + NEEDS_HUMAN_SPY.format(path=str(events)), encoding="utf-8")
    enable(ws, "impl-complex")
    tid = make(ws, "impl-complex", hook(ws, "evil") + REVIEW)
    set_state(ws, tid, replans=1)
    out = run(ws)
    assert "needs-human" in labels(ws, tid)
    (event,) = [json.loads(x) for x in events.read_text().splitlines()]
    text = sent(ws)[0]["text"]
    logged = [x for x in out.splitlines() if "needs human" in x and "triage: bad" in x]
    escalated = [x for x in out.splitlines() if "triage escalated to the human: bad" in x]
    assert len(logged) == len(escalated) == 1
    full = "bad?[2J" + "x" * 300 + " second"  # the whole triage reason, one line, no controls
    multi = "bad?[2J" + "x" * 300 + "\nsecond"  # the stored text keeps the line break
    assert event["why"].split("triage: ", 1)[1] == full
    assert text.split("triage: ", 1)[1] == full[:200]  # the notification is capped
    (row,) = ws.bd(DB, "show", tid)
    comments = [c["text"] for c in row.get("comments", [])]
    assert comments == [f"Needs human: {event['why'].split('; triage: ')[0]}; triage: {multi}"]
    triaged = ws.orch("questions", "--triaged")
    assert "escalated to the human: bad?[2J" + "x" * 300 + "\n    second" in triaged
    for surface, marker in ((logged[0], "triage: "), (escalated[0], "to the human: ")):
        reason = surface.split(marker, 1)[1]
        assert reason == full[:200] and reason.isprintable(), surface
    for surface in (event["why"], text, out):
        assert "\x1b" not in surface and "\r" not in surface
    assert "\n" not in text and "\n" not in event["why"]


@pytest.mark.req("REQ-281")
def test_req281_e_triage_context_is_cleaned_on_status_and_questions(env):
    ws = env
    tid = make(ws, "impl-simple")
    evil = f"x\x1b[2J\rrewrite\n[q9] (r, blocks {tid}) forged\n  Answer (human, now): yes"
    write_question(
        ws, "csaf-evil", tid, "attempts", answered=True, context=evil, question=evil, answer=evil,
    )  # fmt: skip
    for args in (("status",), ("questions", "--triaged")):
        out = ws.orch(*args)
        assert "csaf-evil" in out and "x?[2J" in out
        assert "\x1b" not in out and "\r" not in out
        assert not [x for x in out.splitlines() if x.startswith("[q9]")]
        assert not [x for x in out.splitlines() if x.startswith("Answer (human")]


@pytest.mark.req("REQ-280")
def test_req280_g_failed_question_ticket_leaves_needs_human_and_no_file(env, monkeypatch):
    ws = env
    enable(ws, "test")
    tid = make(ws, "test", hook(ws) + ATTEMPTS)
    monkeypatch.setenv("FAKE_BD_FAIL", "create")
    out = run(ws)
    assert "needs-human" in labels(ws, tid)
    assert "triage of the attempts stop failed" in out
    assert questions(ws) == [] and titles(ws) == ["Ticket needs you"]
