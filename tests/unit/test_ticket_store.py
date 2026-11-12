"""The ticket repository over the sections of state.json (ADR-0124, REQ-587 to REQ-591)."""

from __future__ import annotations

import json

import pytest

from beads_orch.core.units import PendingReview, StaleRecord, UnitKind
from beads_orch.platform.config import C
from beads_orch.store import tickets as store_mod
from beads_orch.store.state import load_state, save_state
from beads_orch.store.tickets import tickets

DB = "db"


@pytest.fixture(autouse=True)
def _fresh_log_set():
    store_mod._LOGGED.clear()


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    return tmp_path


def _disk(st):
    return json.loads((st / "state.json").read_text(encoding="utf-8"))


def _repo_at(version):
    s = {"tickets": {"db:t": {"attempts": 1, "version": version}}, "index": {"t": DB}}
    return s, tickets(s)


def test_req587_unknown_field_kept():
    s = {"tickets": {"db:t": {"attempts": 2, "future": {"a": [1]}}}}
    repo = tickets(s)
    rec = repo.get(DB, "t")
    assert rec.attempts == 2 and rec.extra["future"]["a"] == (1,)
    repo.put(rec.evolve(attempts=3))
    assert s["tickets"]["db:t"]["future"] == {"a": [1]}
    assert s["tickets"]["db:t"]["attempts"] == 3
    cur = repo.get(DB, "t")
    repo.put(cur.evolve(extra={}))
    assert "future" not in s["tickets"]["db:t"]


def test_req587_malformed_field(capsys):
    s = {"tickets": {"db:t": {"attempts": "3", "history": ["a", 1], "branch": "b"}}}
    repo = tickets(s)
    for _ in range(2):
        rec = repo.get(DB, "t")
        assert (rec.attempts, rec.history, rec.branch) == (0, (), "b")
    out = capsys.readouterr().out
    assert out.count("state: db:t attempts malformed (str); read as default") == 1
    assert out.count("state: db:t history malformed (list); read as default") == 1
    repo.put(rec.evolve(sendbacks=1))
    assert s["tickets"]["db:t"]["attempts"] == 0  # the raw value is not kept


def test_req587_malformed_whole_entry(capsys):
    s = {"tickets": {"db:t": ["x"]}}
    rec = tickets(s).get(DB, "t")
    assert (rec.attempts, rec.version, rec.branch) == (0, 1, None)
    assert "state: db:t entry malformed (list); read as default" in capsys.readouterr().out


def test_req681_conflict_sendbacks_round_trip_and_absent_reads_zero():
    s = {"tickets": {"db:old": {"attempts": 1}}}
    repo = tickets(s)
    assert repo.get(DB, "old").conflict_sendbacks == 0
    repo.put(repo.ticket(DB, "t").evolve(conflict_sendbacks=2))
    assert s["tickets"]["db:t"]["conflict_sendbacks"] == 2
    assert repo.get(DB, "t").conflict_sendbacks == 2


def test_req588_missing_ticket_created():
    s = {}
    rec = tickets(s).ticket(DB, "t")
    assert rec.ref.kind is UnitKind.TICKET and rec.version == 1
    assert s["tickets"]["db:t"] == {
        "attempts": 0,
        "review_rounds": 0,
        "sendbacks": 0,
        "conflict_sendbacks": 0,
        "replans": 0,
        "history": [],
        "findings": None,
        "branch": None,
    }
    assert s["index"] == {"t": DB}
    assert tickets(s).db_of("t") == DB and tickets(s).db_of("zz") is None


def test_req588_read_without_creating():
    s = {}
    repo = tickets(s)
    assert repo.get(DB, "t") is None and repo.review(DB, "r") is None
    assert repo.pending_review(DB, "t") is None and repo.reviews_of(DB, "t") == []
    assert list(repo.tickets()) == []
    assert s == {}


def test_tickets_in_key_order():
    s = {"tickets": {"b:2": {}, "a:9": {}, "a:1": {}, "bad": {}}}
    assert [str(r.ref) for r in tickets(s).tickets()] == [
        "ticket:a:1",
        "ticket:a:9",
        "ticket:b:2",
    ]


def test_req589_write_advances_version():
    s, repo = _repo_at(4)
    rec = repo.get(DB, "t")
    assert rec.version == 4
    out = repo.put(rec.evolve(attempts=2))
    assert out.version == 5
    assert s["tickets"]["db:t"]["version"] == 5 and s["tickets"]["db:t"]["schema"] == 1
    # None fields that were absent stay absent
    assert "review_tool" not in s["tickets"]["db:t"]


def test_req589_stale_write_refused():
    s, repo = _repo_at(4)
    rec = repo.get(DB, "t")
    repo.put(rec.evolve(attempts=2))
    before = json.dumps(s, sort_keys=True)
    with pytest.raises(StaleRecord):
        repo.put(rec.evolve(attempts=9))
    assert json.dumps(s, sort_keys=True) == before


def test_req589_parallel_saves_count_both_writes(st):
    (st / "state.json").write_text(
        json.dumps({"tickets": {"db:t": {"attempts": 0, "version": 4}}}), encoding="utf-8"
    )
    s1, s2 = load_state(), load_state()
    r1, r2 = tickets(s1), tickets(s2)
    r1.put(r1.get(DB, "t").evolve(attempts=1))
    r2.put(r2.get(DB, "t").evolve(review_tool="codex"))
    save_state(s1)
    save_state(s2)
    entry = _disk(st)["tickets"]["db:t"]
    assert entry["version"] == 6
    assert entry["attempts"] == 1 and entry["review_tool"] == "codex"


def test_req590_state_of_an_older_orch(st):
    old = {
        "tickets": {
            "db:t": {
                "attempts": 1,
                "review_rounds": 0,
                "sendbacks": 0,
                "replans": 0,
                "history": ["x"],
                "findings": None,
                "branch": "b",
                "legacy": 7,
            },
            "db:r": {
                "attempts": 0,
                "review_rounds": 0,
                "sendbacks": 0,
                "replans": 0,
                "history": [],
                "findings": None,
                "branch": None,
            },
        },
        "reviews": {"db:r": "t"},
        "pending_reviews": {
            "db:t2": {"title": "T", "role": "reviewer", "desc": "D", "started": "s"}
        },
        "index": {"t": DB, "r": DB},
    }
    (st / "state.json").write_text(json.dumps(old), encoding="utf-8")
    s = load_state()
    repo = tickets(s)
    rec = repo.get(DB, "t")
    assert (rec.version, rec.schema) == (1, 1)
    assert repo.review(DB, "r").review_of == "t"
    assert repo.pending_review(DB, "t2") == PendingReview("T", "reviewer", "D", "s")
    repo.put(rec.evolve(attempts=2))
    save_state(s)
    new = _disk(st)
    assert new["tickets"]["db:t"] == {
        **old["tickets"]["db:t"],
        "attempts": 2,
        "version": 2,
        "schema": 1,
    }
    for section in ("reviews", "pending_reviews", "index"):
        assert new[section] == old[section]
    assert new["tickets"]["db:r"] == old["tickets"]["db:r"]


def test_req591_link_find_unlink_review():
    s = {}
    repo = tickets(s)
    rec = repo.link_review(DB, "r1", "t")
    assert (rec.ref.kind, rec.review_of, rec.version) == (UnitKind.REVIEW, "t", 1)
    assert s["reviews"] == {"db:r1": "t"} and "db:r1" in s["tickets"] and s["index"]["r1"] == DB
    assert repo.review(DB, "r1").review_of == "t"
    nxt = repo.put(rec.evolve(attempts=1))
    assert "review_of" not in s["tickets"]["db:r1"] and nxt.review_of == "t"
    repo.unlink_review(DB, "r1")
    assert repo.review(DB, "r1") is None and "db:r1" in s["tickets"]


def test_req591_put_reads_review_of_from_the_mapping():
    s = {}
    repo = tickets(s)
    old = repo.link_review(DB, "r1", "t1")
    repo.link_review(DB, "r1", "t2")
    out = repo.put(old.evolve(attempts=1))
    assert out.review_of == "t2" and repo.review(DB, "r1").review_of == "t2"


def test_req591_reviews_of():
    s = {}
    repo = tickets(s)
    for rid, tid in (("r1", "t"), ("r2", "t"), ("r3", "u")):
        repo.link_review(DB, rid, tid)
    repo.link_review("other", "r9", "t")
    assert repo.reviews_of(DB, "t") == ["r1", "r2"]


def test_req591_pending_review_round_trip():
    s = {}
    repo = tickets(s)
    req = PendingReview("Review t", "reviewer", "desc", "2026-11-05T10:00:00Z")
    repo.set_pending_review(DB, "t", req)
    assert s["pending_reviews"]["db:t"] == {
        "title": "Review t",
        "role": "reviewer",
        "desc": "desc",
        "started": "2026-11-05T10:00:00Z",
    }
    assert repo.pending_review(DB, "t") == req
    repo.clear_pending_review(DB, "t")
    assert repo.pending_review(DB, "t") is None


def test_req589_put_keeps_entry_identity_and_held_records():
    s, repo = _repo_at(4)
    entry = s["tickets"]["db:t"]
    rec = repo.get(DB, "t")
    repo.put(rec.evolve(attempts=2))
    assert s["tickets"]["db:t"] is entry and entry["attempts"] == 2
    assert rec.attempts == 1 and rec.version == 4


def test_req623_commit_returns_saved_version_alone(st):
    (st / "state.json").write_text(
        json.dumps({"tickets": {"db:t": {"attempts": 0, "version": 7}}}), encoding="utf-8"
    )
    s = load_state()
    repo = tickets(s)
    saved = repo.commit(repo.get(DB, "t").evolve(attempts=1))
    assert saved.version == 8 and saved.attempts == 1
    assert _disk(st)["tickets"]["db:t"]["version"] == 8


def test_req623_two_jobs_advance_the_same_ticket(st):
    (st / "state.json").write_text(
        json.dumps({"tickets": {"db:t-1": {"attempts": 0, "version": 7}}}), encoding="utf-8"
    )
    a, b = load_state(), load_state()
    ra, rb = tickets(a), tickets(b)
    ra.commit(ra.get(DB, "t-1").evolve(review_tool="codex"))
    merged = rb.commit(rb.get(DB, "t-1").evolve(sendbacks=1))
    assert merged.version == 9
    assert _disk(st)["tickets"]["db:t-1"]["version"] == 9


# -- the flow node in the record (REQ-662)


def _rows(labels, status="open"):
    return lambda db, tid: (labels, status)


def test_req662_node_in_the_unit_view():
    s = {"tickets": {"db:t": {"node": "attempt-gate"}}}
    rec = tickets(s).get(DB, "t")
    assert rec.node == "attempt-gate"
    assert rec.to_unit().state == "attempt-gate"
    assert tickets({"tickets": {"db:t": {}}}).get(DB, "t").to_unit().state == "start"


def test_req662_record_from_an_older_orch():
    s = {"tickets": {"db:t": {"attempts": 1, "version": 2}}, "index": {"t": DB}}
    repo = tickets(s, _rows(["awaiting-review"]))
    rec = repo.get(DB, "t")
    assert rec.node == "review" and rec.version == 2
    repo.put(rec.evolve(attempts=2))
    assert s["tickets"]["db:t"]["node"] == "review"


@pytest.mark.parametrize(
    ("labels", "status", "approval", "pending", "node"),
    [
        (["needs-human", "ready-to-merge"], "open", None, False, "needs-human"),
        (["ready-to-merge"], "open", {"human": True}, False, "human-approval"),
        (["ready-to-merge"], "open", {"human": False}, False, "merge"),
        (["ready-to-merge"], "open", None, False, "merge"),
        (["awaiting-review"], "open", None, False, "review"),
        ([], "open", None, True, "review"),
        ([], "in_progress", None, False, "implement"),
        ([], "open", None, False, "start"),
    ],
)
def test_req662_derivation_rules(labels, status, approval, pending, node):
    entry = {} if approval is None else {"approval": approval}
    s = {"tickets": {"db:t": entry}}
    if pending:
        s["pending_reviews"] = {"db:t": {"title": "a", "role": "r", "desc": "d", "started": "x"}}
    assert tickets(s, _rows(labels, status)).get(DB, "t").node == node


def test_req662_review_record_starts_at_start():
    s = {"tickets": {"db:r": {}}, "reviews": {"db:r": "t"}}
    assert tickets(s, _rows(["needs-human"])).review(DB, "r").node == "start"


def test_req662_no_row_leaves_node_missing():
    rec = tickets({"tickets": {"db:t": {}}}).get(DB, "t")
    assert rec.node is None


def test_req662_node_and_escalations_round_trip():
    s = {"tickets": {}}
    repo = tickets(s)
    rec = repo.ticket(DB, "t")
    repo.put(rec.evolve(node="merge", escalations=2, extra={"future": 1}))
    got = repo.get(DB, "t")
    assert (got.node, got.escalations, got.extra["future"]) == ("merge", 2, 1)
    assert s["tickets"]["db:t"]["node"] == "merge"


@pytest.mark.parametrize("bad", ["nowhere", 5, "run"])
def test_req662_malformed_node_is_derived(bad):
    s = {"tickets": {"db:t": {"node": bad}}}
    assert tickets(s, _rows(["needs-human"])).get(DB, "t").node == "needs-human"
