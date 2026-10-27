"""A limit stop goes through the question-triage role before needs-human (needs-human-triage 4.1)."""

from __future__ import annotations

import json

import pytest

from tests.integration.test_req_question_triage import DB, make_env, qfile, sent

TRIAGE = 'question_triage = "answer-opus"\nneeds_human_triage = true\n'
OLD_TRIAGE = 'question_triage = "answer-opus"\n'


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


def make(ws, role, description):
    return ws.bd(DB, "create", "Work", "-t", "task", "-l", f"role:{role}", "-d", description)["id"]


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


def write_question(ws, qid, tid, stop, answered):
    d = ws.sys / ".orchestra" / "questions"
    d.mkdir(parents=True, exist_ok=True)
    q = {
        "id": qid, "db": DB, "blocks": tid, "question": "q", "context": "", "options": {},
        "suggest": "", "answerer": "opus", "asked_for": "human", "triage_role": "answer-opus",
        "stop": stop, "asked_at": "2026-01-01 00:00", "answer": None, "mirror": None,
    }  # fmt: skip
    if answered:
        q.update(answer="A", answered_by="architect")
    (d / f"{DB}__{qid}.json").write_text(json.dumps(q))


ATTEMPTS = "FAKE_FAIL_ALWAYS: unfinished\nTEST: true"
REVIEW = "REVIEW: changes_requested\nTEST: true"


@pytest.mark.req("REQ-280")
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
    out = run(ws)
    first = stops(ws)[0]
    assert first["answered_by"] == "architect" and first["general"] is False
    assert f"{tid}: triage answered the attempts stop ({first['id']}), attempts reset" in out
    snap = snaps(ws)[0]
    assert "decision" not in " ".join(snap["labels"]) and titles(ws) == ["Ticket needs you"]
    st = state(ws, tid)
    assert st["history"] and "Attempt with test" in st["history"][0]
    assert not (ws.sys / ".orchestra" / "pending-decisions.json").exists()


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
    tid = make(ws, "impl-simple", hook(ws, "escalate") + "TEST: false")
    run(ws)
    assert len(stops(ws)) == 1 and "needs-human" in labels(ws, tid)
    assert len(snaps(ws)) == 1 and titles(ws) == ["Ticket needs you"]
