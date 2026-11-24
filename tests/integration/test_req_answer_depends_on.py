"""An answer can name tickets the blocked ticket waits for (ADR-0096, beads-orch-g6he)."""

from __future__ import annotations

import contextlib
import json
from types import SimpleNamespace

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app.agents import Part
from beads_orch.app.kinds import answer as kinds_answer
from beads_orch.app.kinds import plan
from beads_orch.core.units import QuestionRecord
from beads_orch.platform.config import C
from beads_orch.services.questions import QuestionRouter

pytestmark = pytest.mark.component("dispatch")

DB = "csaf-toolkit"


def _create(ws, title, *args):
    return ws.bd(DB, "create", title, "-t", "task", *args)["id"]


@pytest.fixture
def env(workspace, monkeypatch, tmp_path):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    monkeypatch.chdir(ws.sys)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    logs: list[str] = []
    monkeypatch.setattr("beads_orch.app.kinds.common.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.work.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.review.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.plan.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.answer.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.rank.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.summary.log", logs.append)
    monkeypatch.setattr("beads_orch.app.specs.log", logs.append)
    monkeypatch.setattr("beads_orch.adapters.specs.log", logs.append)
    ws.bdlog, ws.logs = log, logs
    return ws


def dep_adds(ws):
    if not ws.bdlog.exists():
        return []
    rows = [json.loads(x)["argv"] for x in ws.bdlog.read_text().splitlines()]
    return [r for r in rows if r[:2] == ["dep", "add"]]


def answer(ws, tid, res, db=DB):
    s = {"index": {}, "tickets": {}}
    q = {"id": "q-1", "db": db, "blocks": tid}
    plan._answer_depends_on(q, res, s)
    return s["tickets"].get(f"{db}:{tid}", {}).get("history", [])


@pytest.fixture
def run_answer(env, monkeypatch):
    """Run process_answer / _answer_stop in process with a stubbed agent result."""
    recorded: list[str] = []
    labels: list[tuple] = []
    monkeypatch.setattr("beads_orch.app.kinds.common._select_tool", lambda *a, **k: "t")
    monkeypatch.setattr("beads_orch.app.kinds.rank._select_tool", lambda *a, **k: "t")
    monkeypatch.setattr("beads_orch.app.kinds.work.claimed", lambda *a, **k: True)
    monkeypatch.setattr("beads_orch.app.kinds.review.claimed", lambda *a, **k: True)
    monkeypatch.setattr("beads_orch.app.kinds.plan.claimed", lambda *a, **k: True)
    monkeypatch.setattr("beads_orch.app.kinds.answer.claimed", lambda *a, **k: True)
    monkeypatch.setattr("beads_orch.app.kinds.rank.claimed", lambda *a, **k: True)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.claimed", lambda *a, **k: True)
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.snapshot_lease", lambda *a, **k: contextlib.nullcontext(None)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.snapshot_lease", lambda *a, **k: contextlib.nullcontext(None)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.snapshot_lease", lambda *a, **k: contextlib.nullcontext(None)
    )
    monkeypatch.setattr("beads_orch.app.kinds.common.result_path", lambda snap: "r")
    monkeypatch.setattr("beads_orch.app.kinds.work.result_path", lambda snap: "r")
    monkeypatch.setattr("beads_orch.app.kinds.review.result_path", lambda snap: "r")
    monkeypatch.setattr("beads_orch.app.kinds.plan.result_path", lambda snap: "r")
    monkeypatch.setattr("beads_orch.app.kinds.answer.result_path", lambda snap: "r")
    monkeypatch.setattr("beads_orch.app.kinds.rank.result_path", lambda snap: "r")
    monkeypatch.setattr("beads_orch.app.kinds.summary.result_path", lambda snap: "r")
    monkeypatch.setattr("beads_orch.app.kinds.common.render", lambda *a, **k: "")
    monkeypatch.setattr("beads_orch.app.kinds.rank.render", lambda *a, **k: "")
    monkeypatch.setattr("beads_orch.app.kinds.summary.render", lambda *a, **k: "")
    # test-seam update required by Decision 7 of prompt-budget: the prompt is built from parts
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.render_parts", lambda *a, **k: [Part("", "role-prompt", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.render_parts", lambda *a, **k: [Part("", "role-prompt", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.render_parts", lambda *a, **k: [Part("", "role-prompt", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.render_parts", lambda *a, **k: [Part("", "role-prompt", "")]
    )
    monkeypatch.setattr("beads_orch.app.kinds.common.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.work.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.review.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.plan.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.answer.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.rank.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.work.is_system_level", lambda db: False)
    monkeypatch.setattr("beads_orch.app.kinds.review.is_system_level", lambda db: False)
    monkeypatch.setattr("beads_orch.app.kinds.answer.is_system_level", lambda db: False)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.is_system_level", lambda db: False)
    monkeypatch.setattr("beads_orch.app.kinds.common.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.common.set_status", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.set_status", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.set_status", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.set_status", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.set_status", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.common.needs_human", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.needs_human", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.needs_human", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.needs_human", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.answer.needs_human", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.needs_human", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.needs_human", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.summary.needs_human", lambda *a, **k: None)
    monkeypatch.setattr(beads, "set_status", lambda *a, **k: None)
    monkeypatch.setattr(beads, "label_add", lambda *a, **k: labels.append(("add", *a)))
    monkeypatch.setattr(beads, "label_rm", lambda *a, **k: labels.append(("rm", *a)))

    def record(self, q, a, by, note=None, general=False, **k):
        recorded.append(a)
        return q

    monkeypatch.setattr(QuestionRouter, "answer", record)

    def run(tid, res, db=DB, stop=None, ans="ans-1"):
        q = QuestionRecord(db=db, id="q-1", blocks=tid, question="?", stop=stop)
        monkeypatch.setattr(
            "beads_orch.app.kinds.answer.question_repo",
            lambda: SimpleNamespace(of_ticket=lambda d, t: q),
        )
        monkeypatch.setattr(
            "beads_orch.app.kinds.common.run_agent", lambda *a, **k: (True, res, {})
        )
        monkeypatch.setattr("beads_orch.app.kinds.work.run_agent", lambda *a, **k: (True, res, {}))
        monkeypatch.setattr(
            "beads_orch.app.kinds.review.run_agent", lambda *a, **k: (True, res, {})
        )
        monkeypatch.setattr("beads_orch.app.kinds.plan.run_agent", lambda *a, **k: (True, res, {}))
        monkeypatch.setattr(
            "beads_orch.app.kinds.answer.run_agent", lambda *a, **k: (True, res, {})
        )
        monkeypatch.setattr("beads_orch.app.kinds.rank.run_agent", lambda *a, **k: (True, res, {}))
        monkeypatch.setattr(
            "beads_orch.app.kinds.summary.run_agent", lambda *a, **k: (True, res, {})
        )
        s = {"index": {}, "tickets": {}, "reviews": {}}
        kinds_answer.process_answer(db, {"id": ans}, "answerer", {"kind": "answer"}, s)
        return s, q, recorded, labels

    return run


def test_accepted_id_of_the_same_epic_adds_a_blocks_dependency(env):
    ws = env
    epic = _create(ws, "Epic")
    tid = _create(ws, "Work", "--parent", epic)
    other = _create(ws, "Other", "--parent", epic)
    history = answer(ws, tid, {"depends_on": [other]})
    assert history == [f"Answer q-1: waits for {other}"]
    assert ws.issues(DB)[tid]["deps"] == [other]
    assert f"{tid}: waits for {other} (depends_on of answer q-1)" in ws.logs


def test_rejected_ids_add_nothing(env):
    ws = env
    elsewhere = _create(ws, "Elsewhere", "-l", "change:y")
    closed = _create(ws, "Closed", "-l", "change:x")
    ws.bd(DB, "close", closed)
    root = _create(ws, "Root")
    tid = _create(ws, "Work", "-l", "change:x", "--parent", root)
    child = _create(ws, "Child", "--parent", tid)
    cyc = _create(ws, "Cycle", "-l", "change:x")
    ws.bd(DB, "dep", "add", cyc, tid)
    ws.bdlog.unlink(missing_ok=True)
    ids = [elsewhere, closed, tid, child, root, "nope-1", cyc]
    assert answer(ws, tid, {"depends_on": ids}) == []
    reasons = [
        "not in the ticket's change or epic",
        "closed",
        "the ticket itself",
        "a descendant",
        "an ancestor",
        "show failed",
        f"would close a dependency cycle (chain {cyc} -> {tid})",
    ]
    for x, why in zip(ids, reasons, strict=True):
        assert f"{tid}: depends_on {x!r} rejected: {why}" in ws.logs
    assert dep_adds(ws) == []


@pytest.mark.parametrize("value", ["x", 7, {"id": "x"}, None])
def test_a_value_that_is_not_a_list_is_ignored(env, value):
    ws = env
    tid = _create(ws, "Work", "-l", "change:x")
    assert answer(ws, tid, {"depends_on": value}) == []
    assert f"{tid}: depends_on ignored: not a list" in ws.logs
    assert dep_adds(ws) == []


def test_more_than_20_ids_are_rejected(env):
    ws = env
    tid = _create(ws, "Work", "-l", "change:x")
    ids = [f"nope-{n}" for n in range(25)]
    answer(ws, tid, {"depends_on": ids})
    assert sum("more than 20 ids" in x for x in ws.logs) == 5
    assert dep_adds(ws) == []


def test_a_repeated_answer_run_adds_no_second_dependency(env):
    ws = env
    tid = _create(ws, "Work", "-l", "change:x")
    other = _create(ws, "Other", "-l", "change:x")
    answer(ws, tid, {"depends_on": [other]})
    assert answer(ws, tid, {"depends_on": [other]})
    assert ws.issues(DB)[tid]["deps"] == [other]
    assert len(dep_adds(ws)) == 1
    assert not any("rejected" in x for x in ws.logs)


def test_the_limit_stop_path_applies_the_field(env, monkeypatch):
    ws = env
    tid = _create(ws, "Work", "-l", "change:x")
    other = _create(ws, "Other", "-l", "change:x")
    monkeypatch.setattr(QuestionRouter, "answer", lambda self, q, *a, **k: q)
    s = {"index": {}, "tickets": {}}
    q = QuestionRecord(db=DB, id="q-1", blocks=tid, question="?", stop="attempts")
    kinds_answer._answer_stop(q, {"option": "A", "answer": "rerun", "depends_on": [other]}, s)
    assert ws.issues(DB)[tid]["deps"] == [other]
    assert s["tickets"][f"{DB}:{tid}"]["attempts"] == 0


def test_process_answer_makes_the_ticket_wait_until_the_blocker_closes(env, run_answer):
    ws = env
    blocker = _create(ws, "Blocker", "-l", "change:x")
    tid = _create(ws, "Work", "-l", "change:x")
    assert tid in {i["id"] for i in ws.bd(DB, "ready")}
    s, _q, _rec, _lb = run_answer(
        tid, {"status": "done", "answer": "rerun", "depends_on": [blocker]}
    )
    assert ws.issues(DB)[tid]["deps"] == [blocker]
    assert s["tickets"][f"{DB}:{tid}"]["history"] == [f"Answer q-1: waits for {blocker}"]
    assert tid not in {i["id"] for i in ws.bd(DB, "ready")}
    ws.bd(DB, "close", blocker)
    assert tid in {i["id"] for i in ws.bd(DB, "ready")}


@pytest.mark.parametrize("stop", [None, "attempts"])
def test_escalate_ignores_depends_on(env, run_answer, stop):
    ws = env
    tid = _create(ws, "Work", "-l", "change:x")
    other = _create(ws, "Other", "-l", "change:x")
    ws.bdlog.unlink(missing_ok=True)
    res = {"status": "done", "escalate": True, "reason": "human", "depends_on": [other]}
    ans = _create(ws, "Answer", "-l", "role:answerer")
    s, _q, recorded, labels = run_answer(tid, res, stop=stop, ans=ans)
    assert dep_adds(ws) == []
    assert ws.issues(DB)[tid]["deps"] == []
    assert s["tickets"].get(f"{DB}:{tid}", {}).get("history", []) == []
    if stop:
        assert recorded == ["escalated to the human: human"]
    else:
        assert ("add", DB, ans, "answer:human") in labels
        assert recorded == []


def test_an_existing_ticket_of_another_database_is_rejected(env):
    ws = env
    tid = _create(ws, "Work", "-l", "change:x")
    foreign = ws.bd("csaf-pipeline", "create", "Foreign", "-t", "task", "-l", "change:x")["id"]
    ws.bdlog.unlink(missing_ok=True)
    assert answer(ws, tid, {"depends_on": [foreign]}) == []
    assert dep_adds(ws) == []
    assert ws.issues(DB)[tid]["deps"] == []
    assert ws.issues("csaf-pipeline")[foreign]["deps"] == []
