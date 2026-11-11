"""The question repository over the question folder (ADR-0136, REQ-632, REQ-634, REQ-636)."""

from __future__ import annotations

import json

import pytest

from beads_orch.core.units import QuestionMirror, StaleRecord
from beads_orch.platform import util
from beads_orch.platform.config import C
from beads_orch.store import _fields, questions
from beads_orch.store.questions import FileQuestions


@pytest.fixture(autouse=True)
def qdir(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "qdir", tmp_path / "questions", raising=False)
    _fields._LOGGED.clear()
    questions._SKIPPED.clear()
    return tmp_path / "questions"


def _write(qdir, name, data):
    qdir.mkdir(parents=True, exist_ok=True)
    (qdir / name).write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def _q(qid="q1", **kw):
    return {"db": "db", "id": qid, "blocks": "t1", "question": "Which?", **kw}


def _disk(qdir, qid="q1"):
    return json.loads((qdir / f"db__{qid}.json").read_text(encoding="utf-8"))


def test_req632_known_fields_typed(qdir):
    _write(
        qdir,
        "db__q1.json",
        _q(
            options={"A": "keep"},
            mirror={"db": "sys", "id": "s1"},
            notify_deferred=True,
            general=False,
            suggest="A",
        ),
    )
    rec = FileQuestions().get("db", "q1")
    assert rec.blocks == "t1" and dict(rec.options) == {"A": "keep"}
    assert rec.mirror == QuestionMirror("sys", "s1")
    assert rec.notify_deferred is True and rec.general is False and rec.suggest == "A"
    assert rec.version == 1 and rec.schema == 1


def test_req632_unknown_field_kept(qdir):
    _write(qdir, "db__q1.json", _q(future={"k": [1]}))
    repo = FileQuestions()
    repo.update("db", "q1", lambda q: q.deferred())
    assert _disk(qdir)["future"] == {"k": [1]}


def test_req632_malformed_field(qdir, capsys):
    _write(qdir, "db__q1.json", _q(options="A=keep"))
    _write(qdir, "db__q2.json", _q("q2"))
    repo = FileQuestions()
    for _ in range(2):
        recs = list(repo.questions())
        assert [r.id for r in recs] == ["q1", "q2"] and not recs[0].options
    line = "state: question:db:q1 options malformed (str); read as default"
    assert capsys.readouterr().out.count(line) == 1


def test_req634_write_advances_the_version(qdir):
    _write(qdir, "db__q1.json", _q(version=2, schema=1))
    repo = FileQuestions()
    out = repo.update("db", "q1", lambda q: q.answered("yes", "human", "2026-11-06 10:00", False))
    assert out.version == 3
    disk = _disk(qdir)
    assert disk["version"] == 3 and disk["answer"] == "yes" and disk["schema"] == 1
    assert disk["answered_at"] == "2026-11-06 10:00"


def test_req634_stale_write_refused(qdir):
    _write(qdir, "db__q1.json", _q(version=2))
    repo = FileQuestions()
    base = repo.get("db", "q1")
    repo.put(base.deferred())
    before = (qdir / "db__q1.json").read_bytes()
    assert _disk(qdir)["version"] == 3
    with pytest.raises(StaleRecord):
        repo.put(base.escalated("n"))
    assert (qdir / "db__q1.json").read_bytes() == before


def test_req634_concurrent_field_kept(qdir):
    _write(qdir, "db__q1.json", _q())
    a, b = FileQuestions(), FileQuestions()
    a.update("db", "q1", lambda q: q.mirrored("sys", "s1"))
    # b answers: its change function sees the fresh record, so the mirror stays
    b.update("db", "q1", lambda q: q.answered("yes", "opus", "2026-11-06 10:00", False))
    disk = _disk(qdir)
    assert disk["mirror"] == {"db": "sys", "id": "s1"} and disk["answer"] == "yes"
    assert disk["version"] == 3


def test_req634_claim_once(qdir):
    _write(qdir, "db__q1.json", _q(notify_deferred=True))
    a, b = FileQuestions(), FileQuestions()
    got = [a.claim("db", "q1"), b.claim("db", "q1")]
    assert [g is not None for g in got] == [True, False]
    assert _disk(qdir)["notify_deferred"] is False


def test_req634_claim_refuses_answered(qdir):
    _write(qdir, "db__q1.json", _q(notify_deferred=True, answer="x"))
    assert FileQuestions().claim("db", "q1") is None
    assert FileQuestions().claim("db", "missing") is None


def test_req636_files_of_an_older_orch(qdir):
    _write(qdir, "db__a.json", _q("a"))
    _write(qdir, "db__b.json", _q("b", notify_deferred=True, answerer="opus"))
    _write(
        qdir, "db__c.json", _q("c", answerer="opus", triage_role="worker", notify_deferred=False)
    )
    _write(
        qdir,
        "db__d.json",
        _q("d", answer="ok", answered_by="human", answered_at="2026-11-05 09:00", general=True),
    )
    recs = {r.id: r for r in FileQuestions().questions()}
    assert [r.state.value for r in recs.values()] == ["asked", "deferred", "asked", "answered"]
    assert recs["c"].triage_role == "worker" and recs["d"].answered_at == "2026-11-05 09:00"
    assert all(r.version == 1 and r.schema == 1 for r in recs.values())


def test_req636_unreadable_file(qdir, capsys):
    _write(qdir, "db__q1.json", _q())
    _write(qdir, "db__q9.json", '{"db": "db", "id": "q9", "ques')
    repo = FileQuestions()
    for _ in range(2):
        assert [r.id for r in repo.questions()] == ["q1"]
    assert capsys.readouterr().out.count("questions: db__q9.json unreadable; skipped") == 1


def test_lookups_by_mirror_and_filters(qdir):
    _write(qdir, "db__q1.json", _q(mirror={"db": "sys", "id": "s1"}))
    _write(qdir, "db__q2.json", _q("q2", blocks="t2"))
    repo = FileQuestions()
    assert repo.find("s1").id == "q1" and repo.find("q2").id == "q2" and repo.find("zz") is None
    assert repo.of_ticket("sys", "s1").id == "q1" and repo.of_ticket("db", "s1") is None
    assert [r.id for r in repo.questions(blocks="t2")] == ["q2"]
    assert list(repo.questions(db="other")) == []


def test_written_file_has_version_schema_and_is_atomic(qdir, monkeypatch):
    calls = []
    real = util.atomic_write
    monkeypatch.setattr(
        questions, "atomic_write", lambda p, d, **k: (calls.append(p), real(p, d, **k))
    )
    _write(qdir, "db__q1.json", _q())
    FileQuestions().update("db", "q1", lambda q: q.deferred())
    assert calls == [qdir / "db__q1.json"]
    disk = _disk(qdir)
    assert disk["version"] == 2 and disk["schema"] == 1 and disk["notify_deferred"] is True
