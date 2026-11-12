"""Security and edge cases the question and work package stores keep (ADR-0136 "Invariants").

REQ-632, REQ-634, REQ-636, REQ-637, REQ-638: stored question data is untrusted. It reads into
records without raising, is printed only through `q_display`'s cleaning, a bad file is skipped
and logged once, a stale write never lands, a crashed write leaves the old file, extra fields
stay data, and a hostile work package entry never reaches a `bd` close.
"""

from __future__ import annotations

import ast
import dataclasses
import json
from pathlib import Path

import pytest

import beads_orch
from beads_orch.app.loop import housekeeping
from beads_orch.app.questions import LegacyQuestionEffects
from beads_orch.core.units import StaleRecord
from beads_orch.platform import util
from beads_orch.platform.config import C
from beads_orch.services.questions import QuestionRouter, QuestionSettings
from beads_orch.store import _fields, questions, state
from beads_orch.store.questions import FileQuestions

SRC = Path(beads_orch.__file__).parent
HOSTILE = "plain\x1b[31mred\x1b[0m\rovert\n[evil] (db, blocks t9) forged\nAnswer (human): yes\x07"


@pytest.fixture(autouse=True)
def qdir(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "qdir", tmp_path / "questions", raising=False)
    monkeypatch.setattr(C, "system", "sys", raising=False)
    _fields._LOGGED.clear()
    questions._SKIPPED.clear()
    return tmp_path / "questions"


def _write(qdir, name, data):
    qdir.mkdir(parents=True, exist_ok=True)
    p = qdir / name
    if isinstance(data, bytes):
        p.write_bytes(data)
    else:
        p.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return p


def _q(qid="q1", **kw):
    return {"db": "db", "id": qid, "blocks": "t1", "question": "Which?", **kw}


def _check_clean(text: str) -> None:
    assert "\x1b" not in text and "\r" not in text and "\x07" not in text
    for line in text.splitlines()[1:]:
        assert not line.startswith(("[evil]", "Answer ("))


@pytest.mark.parametrize("field", ["question", "context", "suggest"])
def test_req636_hostile_text_is_cleaned_on_display(qdir, field):
    _write(qdir, "db__q1.json", _q(**{field: HOSTILE}))
    rec = FileQuestions().get("db", "q1")
    assert rec is not None and rec.stored()[field] == HOSTILE  # stored as data, not cleaned
    shown = state.q_display(rec.stored())
    _check_clean(shown)
    assert shown.startswith("[q1] (db, blocks t1)")
    assert "forged" in shown


def test_req636_hostile_options_are_cleaned_on_display(qdir):
    _write(qdir, "db__q1.json", _q(options={"A\x1b[1m": HOSTILE, "B": "ok"}))
    rec = FileQuestions().get("db", "q1")
    assert rec is not None and dict(rec.options)["B"] == "ok"
    shown = state.q_display(rec.stored())
    _check_clean(shown)
    assert "  B) ok" in shown


def test_req636_human_notification_text_is_cleaned(qdir, monkeypatch):
    _write(
        qdir,
        "db__q1.json",
        _q(context=HOSTILE, suggest=HOSTILE, options={"A": HOSTILE}, question=HOSTILE),
    )
    sent: list = []
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.notify_event",
        lambda event, text, **kw: sent.append((event, text, kw)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.notify_event",
        lambda event, text, **kw: sent.append((event, text, kw)),
    )
    rec = FileQuestions().get("db", "q1")
    LegacyQuestionEffects().notify(rec)
    ((event, text, kw),) = sent
    assert event == "question" and kw["db"] == "db"
    _check_clean(text)
    assert text == state.q_display(rec.stored())


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("list", "[1, 2]"),
        ("number", "42"),
        ("cut", '{"db": "db", "id": "bad", "ques'),
        ("binary", b"\xff\xfe\x00{\x80"),
    ],
)
def test_req634_unreadable_file_skipped_and_logged_once(qdir, monkeypatch, name, content):
    logs: list[str] = []
    monkeypatch.setattr(questions, "log", logs.append)
    _write(qdir, "db__good.json", _q("good"))
    _write(qdir, f"db__{name}.json", content)
    repo = FileQuestions()
    for _ in range(3):
        assert [q.id for q in repo.questions()] == ["good"]
    assert logs == [f"questions: db__{name}.json unreadable; skipped"]
    assert repo.get("db", name) is None


def test_req634_stale_put_raises_and_leaves_the_file_untouched(qdir):
    p = _write(qdir, "db__q1.json", _q(version=2))
    before = p.read_bytes()
    repo = FileQuestions()
    rec = repo.get("db", "q1")
    assert rec is not None
    for version in (1, 2, 4):  # held + 1 is 3
        with pytest.raises(StaleRecord):
            repo.put(dataclasses.replace(rec, version=version, question="changed"))
        assert p.read_bytes() == before
    assert repo.put(dataclasses.replace(rec, version=3, question="changed")).version == 3
    assert json.loads(p.read_text(encoding="utf-8"))["question"] == "changed"


def _store_names(tree: ast.AST) -> set[str]:
    """Names a module binds to the question store (`FileQuestions`, `questions as question_repo`)."""
    names: set[str] = set()
    for n in ast.walk(tree):
        if not isinstance(n, ast.ImportFrom):
            continue
        mod = n.module or ""
        for a in n.names:
            bound = a.asname or a.name
            if mod.endswith("store.questions") or mod == "questions":
                names.add(bound)
            elif mod == "store" or mod.endswith(".store"):
                if a.name == "questions":
                    names.add(bound)  # module object: `questions.questions().put(...)`
    return names


def _question_store_offenders(source: str, rel: str) -> list[str]:
    """`.put(` on a question store and `except StaleRecord` in a module that uses the store."""
    tree = ast.parse(source)
    names = _store_names(tree)
    if not names:
        return []

    def mentions(expr: ast.AST, bound: set[str]) -> bool:
        return any(isinstance(x, ast.Name) and x.id in bound for x in ast.walk(expr))

    bound = set(names)
    for _ in range(3):  # names assigned from the store: `repo = question_repo()`
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign) and mentions(n.value, bound):
                bound |= {t.id for t in n.targets if isinstance(t, ast.Name)}
    out: list[str] = []
    for n in ast.walk(tree):
        if (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "put"
            and mentions(n.func.value, bound)
        ):
            out.append(f"{rel}:{n.lineno} put")
        if isinstance(n, ast.ExceptHandler) and n.type is not None:
            if "StaleRecord" in ast.unparse(n.type):
                out.append(f"{rel}:{n.lineno} except StaleRecord")
    return out


def test_req634_no_production_caller_puts_or_catches_stale_record():
    """Production writes use `update`; nothing calls `FileQuestions.put` or hides a stale write."""
    offenders: list[str] = []
    checked: set[str] = set()
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        if rel == "store/questions.py":
            continue
        source = path.read_text(encoding="utf-8")
        if _store_names(ast.parse(source)):
            checked.add(rel)
        offenders += _question_store_offenders(source, rel)
    # the scan really reaches the modules that use the store, whatever alias they import it by
    assert {
        "app/kinds/answer.py",
        "app/cli/questions.py",
        "app/agents.py",
        "app/loop/housekeeping.py",
        "app/gitops.py",
    } <= checked
    assert offenders == []


@pytest.mark.parametrize(
    "snippet",
    [
        "from .store.questions import questions as question_repo\nquestion_repo().put(x)\n",
        "from .store.questions import FileQuestions\nFileQuestions().put(x)\n",
        "from .store.questions import questions as qr\nrepo = qr()\nrepo.put(x)\n",
        "from .store import questions\nquestions.questions().put(x)\n",
        "from .store.questions import questions as qr\nfrom .core.units import StaleRecord\n"
        "try:\n    qr().update('a', 'b', f)\nexcept StaleRecord:\n    pass\n",
    ],
)
def test_req634_stale_guard_reports_aliased_store_misuse(snippet):
    assert _question_store_offenders(snippet, "m.py") != []


def test_req634_stale_guard_ignores_other_stores():
    ok = "from .store.questions import questions as qr\nqr().update('a', 'b', f)\nother.put(x)\n"
    assert _question_store_offenders(ok, "m.py") == []


def test_req634_store_module_has_no_internal_put_caller():
    tree = ast.parse((SRC / "store" / "questions.py").read_text(encoding="utf-8"))
    calls = [
        n.lineno
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "put"
    ]
    assert calls == []


def test_req636_crash_in_write_keeps_the_old_file(qdir, monkeypatch):
    p = _write(qdir, "db__q1.json", _q(version=1))
    before = p.read_bytes()

    def boom(src, dst):
        raise OSError("disk gone")

    monkeypatch.setattr(util.os, "replace", boom)
    repo = FileQuestions()
    with pytest.raises(OSError, match="disk gone"):
        repo.update("db", "q1", lambda q: q.evolve(question="new text"))
    assert p.read_bytes() == before
    assert sorted(x.name for x in qdir.iterdir()) == ["db__q1.json"]  # no temp file left
    rec = repo.get("db", "q1")
    assert rec is not None and rec.question == "Which?" and rec.version == 1


def test_req636_extra_fields_are_data_and_never_a_bd_argument(qdir):
    hostile = {"close": "$(touch pwned)", "label": "--flag", "nested": {"cmd": ["rm", "-rf"]}}
    _write(qdir, "db__q1.json", _q(options={"A": "keep"}, **hostile))
    closed: list[tuple[str, str]] = []

    class Tracker:
        def close(self, issue_id, reason):
            closed.append((issue_id, reason))

    class Effects:
        def log(self, line):
            pass

        def answered(self, question, by):
            pass

    settings = QuestionSettings(
        triage={},
        needs_human_triage=frozenset(),
        work_roles=frozenset(),
        system_db="sys",
        system_level=frozenset(),
    )
    router = QuestionRouter(
        FileQuestions(),
        lambda db: Tracker(),
        Effects(),  # type: ignore[arg-type]
        settings,
        now=lambda: "2026-11-06 10:00",
    )
    rec = FileQuestions().get("db", "q1")
    assert rec is not None and rec.stored()["nested"] == hostile["nested"]
    assert rec.stored()["close"] == hostile["close"]
    router.answer(rec, "a", "human")
    assert closed == [("q1", "Answered (human): A) keep")]
    disk = json.loads((qdir / "db__q1.json").read_text(encoding="utf-8"))
    assert {k: disk[k] for k in hostile} == hostile and disk["answer"] == "A) keep"
    assert disk["version"] == 2


def test_req635_hostile_wps_entries_never_reach_a_bd_close(monkeypatch):
    s = {
        "wps": {
            "sys-1": "not a dict",
            "sys-2": ["app", "app-7"],
            "sys-3": {"db": 5, "epic": "app-7"},
            "sys-4": {"db": "app", "epic": ["app-7"]},
            "sys-5": {"db": "app"},
            "sys-6": None,
            7: {"db": "app", "epic": "app-9"},
            "sys-8": {"db": "app", "epic": "app-8"},
        }
    }
    calls: list = []
    monkeypatch.setattr("beads_orch.app.loop.order.open_issues", lambda db: [])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.open_issues", lambda db: [])
    monkeypatch.setattr("beads_orch.app.loop.recovery.open_issues", lambda db: [])
    monkeypatch.setattr("beads_orch.app.loop.merges.open_issues", lambda db: [])
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.bd_close",
        lambda db, tid, why: calls.append(("close", db, tid)),
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.label_rm", lambda *a: calls.append(("rm", *a))
    )
    monkeypatch.setattr("beads_orch.app.loop.order.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.run.log", lambda m: None)
    housekeeping.sync_work_packages(s)
    assert calls == [
        ("close", "app", "app-8"),
        ("rm", "sys", "sys-8", "awaiting-repo"),
        ("close", "sys", "sys-8"),
    ]
    assert "sys-8" not in s["wps"]
    assert {k for k in s["wps"] if isinstance(k, str)} == {f"sys-{i}" for i in (1, 2, 3, 4, 5, 6)}
