"""`orch status` sections for tickets in review and waiting (ADR-0021 Decision 5)."""

from __future__ import annotations

import json

REPO = "csaf-toolkit"
HEADERS = ("In review:", "Ready to merge:", "Waiting for an answer:", "Waiting for a repo:")


def _ticket(ws, labels="", title="T"):
    return ws.bd(REPO, "create", title, "-t", "task", "-l", labels)["id"]


def _state(ws, **sections):
    f = ws.sys / ".orchestra" / "state.json"
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps(sections), encoding="utf-8")
    return f


def _question(ws, qid, **fields):
    d = ws.sys / ".orchestra" / "questions"
    d.mkdir(parents=True, exist_ok=True)
    q = {"id": qid, "db": REPO} | fields
    (d / f"{REPO}__{qid}.json").write_text(json.dumps(q), encoding="utf-8")


def test_in_review(workspace):
    ws = workspace()
    t = _ticket(ws, "awaiting-review")
    r1 = _ticket(ws)
    r2 = _ticket(ws)
    lonely = _ticket(ws, "awaiting-review")
    closed = _ticket(ws)
    ws.bd(REPO, "close", closed)
    _state(
        ws,
        reviews={
            f"{REPO}:{r1}": t,
            f"{REPO}:{r2}": t,
            f"{REPO}:{closed}": lonely,
            f"other:{r1}": lonely,
        },
    )
    out = ws.orch("status")
    assert "   In review:" in out.splitlines()
    assert f"     {t} → review {r1}, {r2}" in out.splitlines()
    assert f"     {lonely} → review ?" in out.splitlines()


def test_ready_to_merge(workspace):
    ws = workspace()
    a = _ticket(ws, "ready-to-merge")
    b = _ticket(ws, "ready-to-merge")
    out = ws.orch("status")
    assert f"   Ready to merge: {a}, {b}" in out.splitlines()


def test_waiting_for_answer(workspace):
    ws = workspace()
    t = _ticket(ws)
    qid = _ticket(ws)
    _question(ws, qid, blocks=t, answerer="human", question="Which?\nsecond line")
    _question(ws, "done-1", blocks=t, answerer="opus", question="x", answer="y")
    _question(ws, "free-1", answerer="opus", question="no block")
    _question(ws, "gone-1", blocks=t, question="x", db="elsewhere")
    out = ws.orch("status")
    assert "   Waiting for an answer:" in out.splitlines()
    assert f"     {t}: {qid} (human) Which?" in out.splitlines()
    assert "done-1" not in out and "free-1" not in out and "gone-1" not in out


def test_question_text_is_one_line(workspace):
    ws = workspace()
    qid = _ticket(ws)
    _question(ws, qid, blocks="t-1\nrm -rf", question="a" * 200 + "\x1b[31m")
    out = ws.orch("status")
    assert f"     t-1: {qid} (?) {'a' * 80}" in out.splitlines()
    assert "rm -rf" not in out


def test_waiting_for_repo(workspace):
    ws = workspace()
    wp = _ticket(ws, "awaiting-repo")
    stray = _ticket(ws, "awaiting-repo")
    _state(ws, wps={wp: {"db": "csaf-pipeline", "epic": "e-1"}})
    out = ws.orch("status")
    assert "   Waiting for a repo:" in out.splitlines()
    assert f"     {wp} → csaf-pipeline" in out.splitlines()
    assert stray not in "".join(x for x in out.splitlines() if "→" in x)


def test_titles_are_one_line(workspace):
    ws = workspace()
    t = _ticket(ws, "needs-human", title="First\nsecond " + "b" * 100)
    out = ws.orch("status")
    assert f"   {t}: First" in out.splitlines()
    assert "second" not in out


def test_nothing_in_flight_and_no_state_write(workspace):
    ws = workspace()
    _ticket(ws)
    f = _state(ws)
    before = f.read_bytes()
    out = ws.orch("status")
    assert not any(h in out for h in HEADERS)
    assert f.read_bytes() == before


def _running(ws, **extra):
    marker = {"db": REPO, "tid": "r1", "pid": 1, "started": "2026-10-17T10:00:00"} | extra
    _state(ws, running=marker)


def test_running_merge_marker(workspace):
    ws = workspace()
    _running(ws, step="merge", merging="t1")
    out = ws.orch("status")
    assert f"Running: r1 merging t1 ({REPO}) since 2026-10-17T10:00:00" in out.splitlines()


def test_running_older_marker(workspace):
    ws = workspace()
    _running(ws)
    out = ws.orch("status")
    assert f"Running: r1 ({REPO}) since 2026-10-17T10:00:00" in out.splitlines()


def test_no_running_marker(workspace):
    ws = workspace()
    assert "Running:" not in ws.orch("status")
