"""app/ticketflow: fire, the effect registry and the refusal hold (REQ-662, REQ-663, REQ-665)."""

from __future__ import annotations

import pytest

from beads_orch import gitops, journal, state
from beads_orch.app import events, ticketflow
from beads_orch.config import C
from beads_orch.core.events import UnitTransitioned
from beads_orch.core.units import UnitKind, UnitRef
from beads_orch.store.tickets import tickets

GREEN = "attempt-gate>review:green"


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    ticketflow.reset()
    monkeypatch.setattr(events, "publish", lambda *e: published.extend(e))
    monkeypatch.setattr(gitops, "hold_human", lambda *a, **k: held.append(a))
    published.clear()
    held.clear()
    yield tmp_path
    ticketflow.reset()


published: list = []
held: list = []


def seed(node, tid="t-1", **fields):
    s = state.load_state()
    repo = tickets(s)
    rec = repo.ticket("db", tid)
    repo.commit(rec.evolve(node=node, **fields))


def record(tid="t-1"):
    return tickets(state.load_state()).get("db", tid)


def drift_lines():
    return [x for x in journal.read() if x["type"] == "flow-drift"]


def logs(capsys):
    return [x for x in capsys.readouterr().out.splitlines() if "flow refused:" in x]


@pytest.mark.req("REQ-662")
def test_req662_transition_event():
    seed("attempt-gate", attempts=1)
    t = ticketflow.fire("db", "t-1", "gate-green", flags=["review-role"])
    assert t is not None and t.edge.id == GREEN and t.after == "review"
    rec = record()
    assert rec.node == "review"
    (event,) = published
    assert isinstance(event, UnitTransitioned)
    assert event.unit == UnitRef(UnitKind.TICKET, "db", "t-1")
    assert (event.before, event.after, event.version) == ("attempt-gate", "review", rec.version)
    assert held == []


def test_review_unit_runs_the_review_level():
    s = state.load_state()
    repo = tickets(s)
    repo.link_review("db", "r-1", "t-1")
    repo.commit(repo.review("db", "r-1").evolve(node="start"))
    t = ticketflow.fire("db", "review:db:r-1", "dispatched")
    assert t is not None and t.after == "run"
    (event,) = published
    assert event.unit == UnitRef(UnitKind.REVIEW, "db", "r-1")


@pytest.mark.req("REQ-665")
def test_req665_outcome_from_the_wrong_node():
    seed("review")
    version = record().version
    assert ticketflow.fire("db", "t-1", "gate-red") is None
    rec = record()
    assert (rec.node, rec.version) == ("review", version)
    assert held == [("db", "t-1", "flow: no edge for gate-red at review")]
    (line,) = drift_lines()
    assert line["kind"] == "no-rule" and line["from"] == "review" and line["to"] == "review"
    assert line["outcome"] == "gate-red" and line["expected"] is None
    assert published == []


@pytest.mark.req("REQ-665")
def test_req665_journal_off(env, capsys):
    C.general["journal"] = False
    seed("review")
    assert ticketflow.fire("db", "t-1", "gate-red") is None
    assert not (env / "runs.jsonl").exists()
    assert len(held) == 1 and len(logs(capsys)) == 1


@pytest.mark.req("REQ-663")
def test_req663_effect_fails(monkeypatch):
    def boom(db, tid, transition, work):
        raise RuntimeError("effect failed")

    monkeypatch.setitem(ticketflow.EFFECTS, GREEN, boom)
    seed("attempt-gate")
    before = record()
    with pytest.raises(RuntimeError, match="effect failed"):
        ticketflow.fire("db", "t-1", "gate-green", flags=["review-role"])
    after = record()
    assert (after.node, after.version) == (before.node, before.version)
    assert published == []


def test_effect_runs_before_the_save(monkeypatch):
    seen = []
    monkeypatch.setitem(
        ticketflow.EFFECTS, GREEN, lambda db, tid, t, work: seen.append((tid, record().node))
    )
    seed("attempt-gate")
    ticketflow.fire("db", "t-1", "gate-green", flags=["review-role"])
    assert seen == [("t-1", "attempt-gate")] and record().node == "review"


def test_effect_changes_to_the_record_survive_the_save(monkeypatch):
    def write_branch(db, tid, t, work):
        s = state.load_state()
        repo = tickets(s)
        repo.commit(repo.ticket(db, tid).evolve(branch="feature/by-effect"))

    monkeypatch.setitem(ticketflow.EFFECTS, GREEN, write_branch)
    seed("attempt-gate")
    ticketflow.fire("db", "t-1", "gate-green", flags=["review-role"])
    rec = record()
    assert (rec.node, rec.branch) == ("review", "feature/by-effect")
    assert published[0].version == rec.version


def test_refusal_log_limit(capsys):
    # "merged" fits no edge from any node before `merge`: 21 distinct (node, outcome) signatures
    outcomes = ["merged", "closed", "human-approved"]
    nodes = [
        "start",
        "dispatch",
        "implement",
        "post-run-checks",
        "attempt-gate",
        "replan",
        "review",
    ]
    for i, (node, outcome) in enumerate((n, o) for n in nodes for o in outcomes):
        seed(node, tid=f"x-{i}")
        assert ticketflow.fire("db", f"x-{i}", outcome) is None
    out = capsys.readouterr().out.splitlines()
    assert len([x for x in out if "flow refused: ticket:db:" in x]) == 20
    assert len([x for x in out if "flow refused: more signatures" in x]) == 1
    assert len(drift_lines()) == 21


def test_refusal_same_signature_logs_once(capsys):
    for tid in ("a", "b"):
        seed("review", tid=tid)
        assert ticketflow.fire("db", tid, "gate-red") is None
    assert len(logs(capsys)) == 1 and len(drift_lines()) == 2


def test_unknown_flag_raises():
    seed("attempt-gate")
    with pytest.raises(ValueError, match="bogus"):
        ticketflow.fire("db", "t-1", "gate-green", flags=["bogus"])


def test_effect_on_unknown_or_taken_edge_raises(monkeypatch):
    with pytest.raises(ValueError, match="unknown"):
        ticketflow.effect("nope>nada:x")(lambda *a: None)
    monkeypatch.setitem(ticketflow.EFFECTS, GREEN, ticketflow.NONE)
    ticketflow.effect(GREEN)(lambda *a: None)
    with pytest.raises(ValueError, match="already"):
        ticketflow.effect(GREEN)(lambda *a: None)
