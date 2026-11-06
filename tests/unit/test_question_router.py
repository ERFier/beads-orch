"""The question router over in-memory fakes (ADR-0136 Decision 5, REQ-637).

The fakes stand in for `QuestionRepository`, `Tracker` and `QuestionEffects`; the scenarios are
those of the question-triage requirements and of "Repeated questions route the ticket to a
replan" in openspec/specs.
"""

from __future__ import annotations

import ast
import dataclasses
from pathlib import Path

import pytest

import beads_orch
from beads_orch.core.units import QuestionRecord, TicketRecord, UnitKind, UnitRef
from beads_orch.services.questions import (
    AnswerTicket,
    AskRequest,
    QuestionRouter,
    QuestionSettings,
)

SYSTEM = "sys"
REPO = "repo"
SETTINGS = QuestionSettings(
    triage={"impl-simple": "answer-opus", "test": "answer-opus"},
    needs_human_triage=frozenset({"test"}),
    work_roles=frozenset({"impl-simple", "impl-complex", "test", "arch"}),
    system_db=SYSTEM,
    system_level=frozenset({SYSTEM}),
)


class FakeQuestions:
    def __init__(self) -> None:
        self.data: dict[tuple[str, str], QuestionRecord] = {}
        self.writes: list[str] = []

    def get(self, db, qid):
        return self.data.get((db, qid))

    def find(self, any_id):
        return next(
            (q for q in self.data.values() if any_id in (q.id, q.mirror and q.mirror.id)), None
        )

    def of_ticket(self, db, tid):
        return next((q for q in self.data.values() if q.db == db and q.id == tid), None)

    def questions(self, db=None, blocks=None):
        for k in sorted(self.data):
            q = self.data[k]
            if (db is None or q.db == db) and (blocks is None or q.blocks == blocks):
                yield q

    def put(self, record):
        self.data[(record.db, record.id)] = record
        return record

    def update(self, db, qid, change):
        cur = self.data.get((db, qid))
        nxt = change(cur)
        if nxt is None:
            return None
        nxt = dataclasses.replace(nxt, version=(cur.version if cur else 0) + 1)
        self.data[(db, qid)] = nxt
        self.writes.append(f"{db}:{qid}")
        return nxt

    def claim(self, db, qid):
        cur = self.data.get((db, qid))
        if cur is None or cur.notify_deferred is not True or cur.answer:
            return None
        return self.update(db, qid, lambda r: r.released() if r else None)


class FakeTracker:
    def __init__(self, issues: dict[str, dict]) -> None:
        self.issues = issues
        self.closed: list[tuple[str, str]] = []

    def get(self, issue_id, *, check=True):
        return self.issues.get(issue_id)

    def add_label(self, issue_id, label):
        labels = self.issues[issue_id]["labels"]
        if label not in labels:
            labels.append(label)

    def remove_label(self, issue_id, label, *, check=False):
        labels = self.issues[issue_id]["labels"]
        if label in labels:
            labels.remove(label)

    def add_dependency(self, blocked, blocker, type=None):
        self.issues[blocked].setdefault("dependencies", []).append(
            {"id": blocker, "dependency_type": "blocks"}
        )
        return True

    def set_status(self, issue_id, status):
        self.issues[issue_id]["status"] = status

    def close(self, issue_id, reason):
        self.closed.append((issue_id, reason))
        self.issues[issue_id]["status"] = "closed"


class FakeEffects:
    def __init__(self, trackers: dict[str, FakeTracker]) -> None:
        self.trackers = trackers
        self.keyed: dict[tuple[str, str], str] = {}
        self.notified: list[QuestionRecord] = []
        self.answers: list[tuple[dict, str]] = []
        self.lines: list[str] = []

    def ensure_ticket(self, db, key, title, body, labels, priority, *, under=None, closed_ok=True):
        found = self.keyed.get((db, key))
        if found and (closed_ok or self.trackers[db].issues[found]["status"] != "closed"):
            return found
        tid = f"{db}-q{len(self.keyed) + 1}"
        self.keyed[(db, key)] = tid
        self.trackers[db].issues[tid] = {
            "id": tid,
            "labels": list(labels),
            "status": "open",
            "priority": priority,
            "body": body,
        }
        return tid

    def key_part(self, text):
        return str(abs(hash(text)) % 10**8)

    def describe(self, question):
        return f"[{question.id}] {question.question}"

    def set_role(self, db, tid, old, new):
        if old:
            self.trackers[db].remove_label(tid, f"role:{old}")
        self.trackers[db].add_label(tid, f"role:{new}")

    def notify(self, question):
        self.notified.append(question)

    def answered(self, question, by):
        self.answers.append((question.stored(), by))

    def log(self, line):
        self.lines.append(line)


class Env:
    def __init__(self, role="impl-simple") -> None:
        self.repo = FakeTracker(
            {"t1": {"id": "t1", "labels": [f"role:{role}"], "status": "in_progress"}}
        )
        self.system = FakeTracker({})
        self.trackers = {REPO: self.repo, SYSTEM: self.system}
        self.store = FakeQuestions()
        self.effects = FakeEffects(self.trackers)
        self.clock = "2026-11-06 10:00"
        self.router = QuestionRouter(
            self.store,
            self.trackers.__getitem__,
            self.effects,
            SETTINGS,
            now=lambda: self.clock,
        )

    def ask(self, text="Which one?", answerer="human", **kw) -> str:
        req = AskRequest(
            db=kw.pop("db", REPO),
            blocks="t1",
            question=text,
            context=kw.pop("context", "ctx"),
            options=kw.pop("options", {"a": "keep", "b": "drop"}),
            suggest=kw.pop("suggest", "A"),
            answerer=answerer,
            **kw,
        )
        return self.router.ask(req, self.repo.issues["t1"])

    def seed(self, qid, *, answer=None, by=None, at=None, **kw) -> QuestionRecord:
        rec = QuestionRecord(
            db=REPO,
            id=qid,
            blocks="t1",
            question=kw.pop("question", f"question {qid}?"),
            answerer=kw.pop("answerer", "human"),
            asked_at=kw.pop("asked_at", "2026-11-06 09:00"),
            answer=answer,
            answered_by=by,
            answered_at=at,
            **kw,
        )
        self.repo.issues.setdefault(qid, {"id": qid, "labels": ["question"], "status": "open"})
        return self.store.put(rec)

    @property
    def only(self) -> QuestionRecord:
        (rec,) = [q for q in self.store.questions() if not q.answer]
        return rec

    def labels(self, qid: str, db: str = REPO) -> list[str]:
        return self.trackers[db].issues[qid]["labels"]


def ticket(**kw) -> TicketRecord:
    return TicketRecord(UnitRef(UnitKind.TICKET, REPO, "t1"), history=("earlier",), **kw)


def test_req637_ask_prints_the_same_line():
    env = Env("arch")
    line = env.ask(answerer="opus")
    qid = env.only.id
    assert line == f"Question {qid} created. Stop working now."
    assert "role:answer-opus" in env.labels(qid) and "question" in env.labels(qid)
    assert qid in [d["id"] for d in env.repo.issues["t1"]["dependencies"]]
    rec = env.only
    assert (rec.options, rec.asked_for, rec.answerer, rec.answer) == (
        {"A": "keep", "B": "drop"},
        "opus",
        "opus",
        None,
    )
    assert env.effects.notified == []


def test_req637_replayed_ask():
    env = Env("arch")
    # a first ask that was cut off after the question file: no block link, no mirror yet
    first = env.seed(
        "repo-q1",
        question="Which one?",
        answerer="system",
        asked_for="system",
        context="ctx",
        options={"A": "keep", "B": "drop"},
        suggest="A",
    )
    line = env.ask(answerer="system")
    assert line == f"Question {first.id} created. Stop working now."
    assert [q.id for q in env.store.questions()] == [first.id]
    assert [d["id"] for d in env.repo.issues["t1"]["dependencies"]] == [first.id]
    mirror = env.store.get(REPO, first.id).mirror
    assert mirror is not None and mirror.db == SYSTEM
    assert "role:answer-system" in env.labels(mirror.id, SYSTEM)
    again = env.ask(answerer="system")  # a second replay changes nothing
    assert again == line and len(env.effects.keyed) == 1


def test_req637_service_imports():
    path = Path(beads_orch.__file__).parent / "services" / "questions.py"
    allowed = {"core", "ports", "services"}
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom):
            if node.level:  # `from ..core.units import x`: the top package is the layer
                assert node.level == 2 and (node.module or "").split(".")[0] in allowed, node.lineno
            else:
                assert not (node.module or "").startswith("beads_orch"), node.lineno
        elif isinstance(node, ast.Import):
            assert not any(a.name.startswith("beads_orch") for a in node.names), node.lineno


@pytest.mark.parametrize(
    ("role", "answerer", "label"),
    [
        ("arch", "human", "answer:human"),  # role without triage
        ("arch", "system", "answer:system"),
        ("arch", "opus", "role:answer-opus"),
    ],
)
def test_req637_label_follows_the_answerer(role, answerer, label):
    env = Env(role)
    env.ask(answerer=answerer)
    assert label in env.labels(env.only.id)
    assert (env.effects.notified != []) == (answerer == "human")


def test_req637_human_question_notifies_once_without_triage():
    env = Env("arch")
    env.ask()
    assert [q.id for q in env.effects.notified] == [env.only.id]
    assert env.only.notify_deferred is False  # claimed by the notifier


def test_req637_system_question_in_system_repo_goes_to_opus():
    env = Env("arch")
    env.system.issues["t1"] = {"id": "t1", "labels": ["role:arch"], "status": "open"}
    env.router.ask(AskRequest(SYSTEM, "t1", "Q?", None, {}, "", "system"), env.system.issues["t1"])
    (rec,) = env.store.questions()
    assert "role:answer-system" in env.labels(rec.id, SYSTEM)


def test_req637_triage_role_takes_a_human_question():
    env = Env()
    env.ask()
    rec = env.only
    assert "role:answer-opus" in env.labels(rec.id) and "answer:human" not in env.labels(rec.id)
    assert env.effects.notified == []
    assert (rec.asked_for, rec.triage_role, rec.answerer) == ("human", "answer-opus", "opus")
    assert env.effects.lines == [f"{rec.id}: question for the human on t1 triaged to answer-opus"]


def test_req637_replay_after_triage_names_the_existing_question():
    env = Env()
    first = env.ask()
    assert env.ask() == first
    assert len(list(env.store.questions())) == 1


def test_req637_reuse_answers_a_literal_repeat():
    env = Env()
    env.seed(
        "q1",
        question="May this ticket also change tests/affected.py?",
        answer="A) allow the entry",
        by="human",
        at="2026-11-06 09:30",
    )
    line = env.ask("may this ticket also change  TESTS/affected.py")
    new = next(q for q in env.store.questions() if q.id != "q1")
    assert line == (
        f"Question {new.id} repeats q1, already answered: A) allow the entry. "
        "Continue with this answer; do not ask it again."
    )
    assert "Stop working now" not in line
    assert (new.reused_from, new.answered_by) == ("q1", "orch")
    assert new.answer == "same as q1: A) allow the entry"
    assert new.id in [i for i, _ in env.repo.closed]
    assert env.effects.notified == []
    # the earlier answer reaches the agent once: the log line does not repeat it
    assert env.effects.lines[-1] == f"{new.id}: repeats q1 on t1, answered from it"
    assert env.effects.lines[-2] == f"{new.id} answered (orch)"


def test_req637_reuse_is_printed_on_one_line():
    env = Env()
    env.seed("q1", question="Same?", answer="line one\nline two", by="human", at="x")
    line = env.ask("Same?")
    assert "\n" not in line and "line one line two" in line


def test_req637_reuse_counts_as_a_question():
    env = Env()
    env.seed("q1", question="Same?", answer="A", by="human", at="x")
    env.ask("Same?")
    assert env.router.since_replan(REPO, "t1", None) == 2


@pytest.mark.parametrize(
    ("earlier", "asked"),
    [
        ({"question": "Change a.py?"}, "Change b.py?"),  # similar but different
        ({"question": "Same?", "by": "orch"}, "Same?"),  # earlier answer from orch
    ],
)
def test_req637_no_reuse(earlier, asked):
    env = Env()
    env.seed(
        "q1",
        question=earlier["question"],
        answer="routed to replan: question 3 on this ticket",
        by=earlier.get("by", "human"),
        at="x",
    )
    line = env.ask(asked)
    assert line.endswith("Stop working now.")
    assert env.only.reused_from is None


def test_req637_second_repeat_follows_the_normal_path():
    env = Env()
    env.seed("q1", question="Same?", answer="A", by="human", at="x")
    env.ask("Same?")  # reused once
    line = env.ask("Same?")
    assert line.endswith("Stop working now.")
    assert env.only.reused_from is None and env.only.answerer == "human"  # deferred as the third


def test_req637_third_human_question_routes_to_replan():
    env = Env("impl-complex")
    env.seed("q1", answer="A", by="human", at="x")
    env.seed("q2", answer="B", by="human", at="y")
    env.ask()
    qid = env.only.id
    assert env.only.notify_deferred is True and env.effects.notified == []
    routed, nxt = env.router.route(
        REPO, "t1", "impl-complex", ticket(attempts=1, review_rounds=2), "replan"
    )
    assert routed
    done = env.store.get(REPO, qid)
    assert (done.answer, done.answered_by, done.notify_deferred) == (
        "routed to replan: question 3 on this ticket",
        "orch",
        False,
    )
    assert "role:replan" in env.labels("t1") and "role:impl-complex" not in env.labels("t1")
    assert (nxt.attempts, nxt.review_rounds, nxt.questions_at_replan) == (0, 0, 3)
    assert nxt.history == ("earlier", "Routed to replan: question 3 on this ticket")
    assert env.effects.notified == []
    assert env.effects.lines[-1] == (
        "t1: question 3 on this ticket, routed to replan (impl-complex → replan)"
    )


def test_req637_replan_limit_reached_notifies_once():
    env = Env("impl-complex")
    env.seed("q1", answer="A", by="human", at="x")
    env.seed("q2", answer="B", by="human", at="y")
    env.ask()
    start = ticket(replans=1)
    routed, nxt = env.router.route(REPO, "t1", "impl-complex", start, "replan")
    assert not routed and nxt is start
    assert [q.id for q in env.effects.notified] == [env.only.id]
    assert "answer:human" in env.labels(env.only.id)


def test_req637_second_question_notifies_at_once_and_is_not_routed():
    env = Env("impl-complex")
    env.seed("q1", answer="A", by="human", at="x")
    env.ask()
    assert len(env.effects.notified) == 1 and env.only.notify_deferred is False
    routed, _ = env.router.route(REPO, "t1", "impl-complex", ticket(), "replan")
    assert not routed and len(env.effects.notified) == 1


def test_req637_third_question_to_an_agent_is_not_routed():
    env = Env("impl-complex")
    env.seed("q1", answer="A", by="human", at="x")
    env.seed("q2", answer="B", by="human", at="y")
    env.ask(answerer="opus")
    assert "role:answer-opus" in env.labels(env.only.id)
    routed, _ = env.router.route(REPO, "t1", "impl-complex", ticket(), "replan")
    assert not routed and env.effects.notified == []


def test_req637_replan_limit_with_triage_goes_to_the_triage_role():
    env = Env("impl-simple")
    env.seed("q1", answer="A", by="human", at="x", asked_at="2026-11-06 08:00")
    env.seed("q2", answer="B", by="human", at="y", asked_at="2026-11-06 08:30")
    env.ask()
    assert env.only.notify_deferred is True  # the ask could not know the replan count
    routed, _ = env.router.route(REPO, "t1", "impl-simple", ticket(replans=1), "replan")
    assert not routed
    rec = env.only
    assert "role:answer-opus" in env.labels(rec.id) and rec.triage_role == "answer-opus"
    assert (rec.answerer, rec.notify_deferred) == ("opus", False)
    assert env.effects.notified == []


def test_req637_deferred_question_after_a_crashed_run_is_triaged_once():
    env = Env("impl-simple")
    env.seed("q1", answer="A", by="human", at="x")
    env.seed("q2", answer="B", by="human", at="y")
    env.ask()
    deferred = list(env.store.questions())
    env.router.release(deferred)
    env.router.release(deferred)  # a second pass finds nothing to claim
    assert env.effects.notified == []
    assert (
        env.effects.lines.count(
            f"{env.only.id}: question for the human on t1 triaged to answer-opus"
        )
        == 1
    )


def test_req637_released_deferred_question_without_triage_notifies_once():
    env = Env("arch")
    env.seed("q1", answer="A", by="human", at="x")
    env.seed("q2", answer="B", by="human", at="y")
    env.ask()
    env.router.release(list(env.store.questions()))
    env.router.release(list(env.store.questions()))
    assert [q.id for q in env.effects.notified] == [env.only.id]


def test_req637_stop_question_goes_to_the_triage_role():
    env = Env("test")
    assert env.router.ask_stop(REPO, "t1", "attempts", "too many failed attempts", "ctx" * 3000)
    rec = env.only
    assert (rec.stop, rec.asked_for, rec.triage_role, rec.answerer) == (
        "attempts",
        "human",
        "answer-opus",
        "opus",
    )
    assert len(rec.context or "") == 4000
    assert "role:answer-opus" in env.labels(rec.id)
    assert rec.id in [d["id"] for d in env.repo.issues["t1"]["dependencies"]]
    assert env.repo.issues["t1"]["labels"] == ["role:test"]
    assert env.effects.notified == []
    assert env.effects.lines == [
        f"t1: too many failed attempts, triaged to answer-opus as {rec.id}"
    ]


def test_req637_stop_triage_once_per_cause():
    env = Env("test")
    assert env.router.ask_stop(REPO, "t1", "attempts", "why", "c")
    first = env.only.id
    env.router.answer(env.only, "A", "architect")
    assert env.router.earlier_stop(REPO, "t1", "attempts") == first
    assert not env.router.ask_stop(REPO, "t1", "attempts", "why", "c")  # second stop
    assert env.router.ask_stop(REPO, "t1", "review-rounds", "why", "c")  # other cause
    assert len(list(env.store.questions())) == 2


def test_req637_stop_without_needs_human_triage_stays_with_needs_human():
    env = Env("impl-simple")  # triage role, but no needs_human_triage
    assert not env.router.ask_stop(REPO, "t1", "attempts", "why", "c")
    assert list(env.store.questions()) == []


def test_req637_stop_failure_falls_back_to_needs_human():
    env = Env("test")
    del env.repo.issues["t1"]
    assert not env.router.ask_stop(REPO, "t1", "attempts", "why", "c")
    assert env.effects.lines == [
        "t1: triage of the attempts stop failed (RuntimeError), needs-human"
    ]


def test_req637_stop_questions_do_not_count_toward_replan():
    env = Env("test")
    env.router.ask_stop(REPO, "t1", "attempts", "why", "c")
    env.ask(text="one?")
    env.ask(text="two?")
    assert env.router.since_replan(REPO, "t1", None) == 2


@pytest.mark.parametrize(("at", "want"), [(None, 3), (-1, 3), (True, 3), ("3", 3), (1, 2)])
def test_req637_questions_since_replan_reads_a_bad_count_as_zero(at, want):
    env = Env("arch")
    for i in range(3):
        env.seed(f"q{i}", question=f"{i}?")
    assert env.router.since_replan(REPO, "t1", at) == want


def test_req637_escalated_triage_goes_to_the_human_with_the_reason():
    env = Env()
    env.ask()
    rec = env.only
    env.repo.issues[rec.id]["status"] = "in_progress"
    env.repo.issues[rec.id]["labels"] = ["question", "role:answer-opus"]
    out = env.router.escalate(
        rec,
        "product decision: which output format",
        ticket=AnswerTicket(REPO, rec.id, "answer-opus"),
    )
    assert (out.answerer, out.opus_note) == ("human", "product decision: which output format")
    assert "answer:human" in env.labels(rec.id) and "role:answer-opus" not in env.labels(rec.id)
    assert env.repo.issues[rec.id]["status"] == "open"
    assert [q.id for q in env.effects.notified] == [rec.id]
    assert env.effects.notified[0].opus_note == "product decision: which output format"
    assert env.effects.lines[-1] == (
        f"{rec.id}: triage escalated to the human: product decision: which output format"
    )


def test_req637_answer_records_by_who_and_closes_ticket_and_mirror():
    env = Env("arch")
    env.ask(answerer="system")
    rec = env.only
    assert rec.mirror is not None
    out = env.router.answer(rec, "b", "architect", note="because", general=True)
    assert out.answer == "B) drop — because"
    assert (out.answered_by, out.answered_at, out.general) == ("architect", env.clock, True)
    reason = "Answered (architect): B) drop — because"
    assert env.repo.closed == [(rec.id, reason)] and env.system.closed == [(rec.mirror.id, reason)]
    ((stored, by),) = env.effects.answers
    assert by == "architect" and stored["general"] is True and stored["answer"] == out.answer
    assert env.effects.lines[-1] == f"{rec.id} answered (architect): B) drop — because"


def test_req637_answer_of_a_stop_is_not_general():
    env = Env("test")
    env.router.ask_stop(REPO, "t1", "attempts", "why", "c")
    out = env.router.answer(env.only, "fixed it", "architect", general=False)
    assert (out.answer, out.general) == ("fixed it", False)
    assert env.effects.answers[0][0]["general"] is False
