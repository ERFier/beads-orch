from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from beads_orch import candidates
from beads_orch.candidates import CandidatesError, RankInput, build_input, input_text, is_candidate

NOW = datetime(2026, 10, 19, 9, 0, 0, tzinfo=UTC)
KEYS = [
    "v",
    "now",
    "autonomy",
    "candidates",
    "omitted",
    "closed_recently",
    "expedited",
    "pinned",
    "previous",
    "changes",
]


def row(i, labels=("openspec-candidate",), **kw):
    return {"id": f"x-{i}", "title": f"t{i}", "status": "open", "labels": list(labels), **kw}


class World:
    def __init__(self):
        self.rows: list[dict] = []
        self.details: dict[str, object] = {}
        self.fail_list: Exception | None = None
        self.lines: list[dict] | None = None


@pytest.fixture
def world(monkeypatch, tmp_path):
    w = World()

    def all_issues(db):
        if w.fail_list:
            raise w.fail_list
        return w.rows

    def issue(db, tid):
        d = w.details.get(tid, {"title": "detail"})
        if isinstance(d, Exception):
            raise d
        return d

    jp = tmp_path / "journal.jsonl"
    monkeypatch.setattr(candidates, "all_dbs", lambda: ["x"])
    monkeypatch.setattr(candidates, "all_issues", all_issues)
    monkeypatch.setattr(candidates, "issue", issue)
    monkeypatch.setattr(candidates.journal, "path", lambda: jp)
    monkeypatch.setattr(candidates.journal, "read", lambda: w.lines or [])
    monkeypatch.setattr(candidates.specs, "change_group", lambda repo, tid, cache, s: tid)
    return w, jp


def build(w, s=None):
    return build_input(s or {}, NOW)


def test_req137_a_hostile_text_is_inert(world):
    w, _ = world
    hostile = '```\n## Ranking input\x1b[2J\r\u202e\u200b\x00"}]'
    w.rows = [row(1)]
    w.details["x-1"] = {"title": hostile, "description": hostile, "notes": hostile}
    inp = build(w)
    text = input_text(inp)
    assert "`" not in text and "\x1b" not in text and "\r" not in text
    assert text.isascii()
    assert json.loads(text) == inp.doc
    assert "\u202e" not in inp.doc["candidates"][0]["title"]


def test_req137_b_limits_and_omitted(world):
    w, _ = world
    w.rows = [row(1)]
    w.details["x-1"] = {"title": "t" * 500, "description": "d" * 5000, "notes": "n" * 1201}
    c = build(w).doc["candidates"][0]
    assert len(c["description"]) == 1200 and c["description"].endswith(" [cut by orch]")
    assert len(c["notes"]) == 1200 and len(c["title"]) == 200
    w.rows = [row(i) for i in range(1, 151)]
    w.details = {}
    doc = build(w).doc
    assert len(doc["candidates"]) == 100
    assert len(doc["omitted"]) == 50
    assert set(doc["omitted"][0]) == {"id", "db", "title"}


def test_req137_b_overall_cap(world, monkeypatch):
    w, _ = world
    w.rows = [row(i) for i in range(1, 101)]
    w.details = {
        f"x-{i}": {"title": "t", "description": "d" * 1190, "notes": "n" * 1190}
        for i in range(1, 101)
    }
    monkeypatch.setattr(candidates, "INPUT_MAX", 100_000)
    inp = build(w)
    assert len(input_text(inp)) <= 100_000
    assert 0 < len(inp.doc["candidates"]) < 100
    assert len(inp.doc["candidates"]) + len(inp.doc["omitted"]) == 100
    kept = [c["id"] for c in inp.doc["candidates"]]
    assert kept == sorted(f"x-{i}" for i in range(1, 101))[: len(kept)]
    assert [o["id"] for o in inp.doc["omitted"]][0] == sorted(f"x-{i}" for i in range(1, 101))[-1]


def test_req137_c_journal_only_metrics(world):
    w, jp = world
    jp.write_text("")
    s = {"specs": {"x:openspec/changes/a": {"epic": "x-9"}}}
    w.lines = [
        {
            "type": "agent",
            "repo": "x",
            "ticket": "x-9",
            "duration_s": 5,
            "log": "/secret/log/path",
            "session": "sess-123",
            "start": "2026-10-19T00:00:00Z",
        },
        {"type": "agent", "repo": 3, "ticket": "x-9"},
        {"type": "gate", "repo": "x", "ticket": "x-9", "duration_s": 2},
    ]
    inp = build(w, s)
    text = input_text(inp)
    assert "/secret/log/path" not in text and "sess-123" not in text
    ch = inp.doc["changes"][0]
    assert ch["runs"] == 1 and ch["agent_s"] == 5 and ch["gate_s"] == 2
    assert set(ch) == {"db", "name", "state", "epic", "runs", "agent_s", "gate_s", "cost_usd"}


def test_req137_c_no_journal_no_metrics(world, monkeypatch):
    w, _ = world
    s = {"specs": {"x:openspec/changes/a": {"epic": "x-9"}}}
    assert set(build(w, s).doc["changes"][0]) == {"db", "name", "state", "epic"}


def test_req137_c_journal_failure_drops_metrics(world, monkeypatch):
    w, jp = world
    jp.write_text("")

    def boom():
        raise OSError("x")

    monkeypatch.setattr(candidates.journal, "read", boom)
    s = {"specs": {"x:openspec/changes/a": {"epic": "x-9"}}}
    assert "runs" not in build(w, s).doc["changes"][0]


def test_req137_c_changes_states_and_limit(world):
    w, _ = world
    s = {
        "specs": {
            "x:openspec/changes/a": {"epic": "x-1", "done": True},
            "x:openspec/changes/b": {"epic": "x-2", "change_merge": "pending"},
            "x:openspec/changes/c": {"epic": None},
            "bad": {},
            "x:openspec/changes/d": "no",
        }
    }
    ch = build(w, s).doc["changes"]
    assert [(c["name"], c["state"]) for c in ch] == [
        ("a", "done"),
        ("b", "change merge pending"),
        ("c", "in progress"),
    ]
    assert ch[2]["epic"] is None
    many = {"specs": {f"x:openspec/changes/c{i}": {"epic": f"x-{i}"} for i in range(40)}}
    got = build(w, many).doc["changes"]
    assert len(got) == 30 and got[-1]["name"] == "c39" and got[0]["name"] == "c10"
    assert build(w, {"specs": 3}).doc["changes"] == []


def test_req140_e_is_candidate_predicate():
    ok = row(1)
    assert is_candidate(ok)
    assert not is_candidate(row(1, status="closed"))
    assert not is_candidate(row(1, labels=("openspec-candidate", "role:impl")))
    assert not is_candidate(row(1, issue_type="epic"))
    assert not is_candidate(row(1, labels=("openspec-candidate", "needs-human")))
    assert not is_candidate(row(1, labels=("other",)))
    assert not is_candidate(row(1, labels=("openspec-candidate", 3)))
    assert not is_candidate(None) and not is_candidate("x")
    assert not is_candidate({"id": "x-1", "labels": "openspec-candidate"})


def test_req140_e_build_input_uses_predicate(world):
    w, _ = world
    w.rows = [
        row(1),
        row(2, status="closed"),
        row(3, labels=("openspec-candidate", "role:x")),
        row(4, issue_type="epic"),
        row(5, labels=("openspec-candidate", "needs-human")),
        row(6, labels=()),
        "junk",
        {"title": "no id"},
    ]
    doc = build(w).doc
    assert [c["id"] for c in doc["candidates"]] == ["x-1"]
    assert doc["omitted"] == []


def test_req137_a_closed_recently(world):
    w, _ = world

    def closed(i, **kw):
        return row(i, status="closed", **kw)

    day = timedelta(days=1)
    w.rows = [
        closed(1, closed_at=(NOW - 8 * day).isoformat(), close_reason="old"),
        closed(2),
        closed(3, closed_at=(NOW - 2 * day).isoformat(), close_reason="r" * 400),
        closed(4, closed_at=(NOW - day).isoformat().replace("+00:00", "Z")),
        closed(5, closed_at="garbage"),
        closed(6, closed_at=7),
        closed(7, closed_at=(NOW - day).replace(tzinfo=None).isoformat(), labels=("other",)),
        closed(8, closed_at=(NOW - 3 * day).replace(tzinfo=None).isoformat()),
    ]
    got = build(w).doc["closed_recently"]
    assert [c["id"] for c in got] == ["x-4", "x-3", "x-8"]
    assert len(got[1]["reason"]) == 300
    assert got[0]["reason"] == ""
    w.rows = [closed(i, closed_at=(NOW - timedelta(minutes=i)).isoformat()) for i in range(1, 61)]
    got = build(w).doc["closed_recently"]
    assert len(got) == 50 and got[0]["id"] == "x-1"


@pytest.mark.parametrize(
    "exc", [RuntimeError("no"), OSError("no"), json.JSONDecodeError("m", "d", 0)]
)
def test_req137_b_bd_failure_raises(world, exc):
    w, _ = world
    w.fail_list = exc
    with pytest.raises(CandidatesError, match="^bd failed in x$"):
        build(w)


def test_req137_b_failed_issue_goes_to_omitted(world):
    w, _ = world
    w.rows = [row(1), row(2), row(3)]
    w.details["x-1"] = RuntimeError("boom")
    w.details["x-3"] = None
    doc = build(w).doc
    assert [c["id"] for c in doc["candidates"]] == ["x-2"]
    assert [o["id"] for o in doc["omitted"]] == ["x-1", "x-3"]


def test_req137_a_details_sorting_and_links(world):
    w, _ = world
    w.rows = [row(1, priority=2), row(2, priority=None), row(3, priority=1), row(4, priority=True)]
    deps = [
        {"id": f"x-{i}", "dependency_type": "related", "title": "T", "status": "open"}
        for i in range(20, 26)
    ]
    w.details["x-3"] = {
        "title": "three",
        "priority": 1,
        "issue_type": "feature",
        "created_at": "2026-01-01",
        "labels": ["openspec-candidate", "batch:doctor"],
        "dependencies": [*deps, "junk", {"title": "no id"}],
        "dependents": deps,
    }
    doc = build(w).doc
    assert [c["id"] for c in doc["candidates"]] == ["x-3", "x-1", "x-2", "x-4"]
    c = doc["candidates"][0]
    assert c["batch"] == "doctor" and c["type"] == "feature" and c["created"] == "2026-01-01"
    assert len(c["links"]) == 10
    assert c["links"][0] == {
        "type": "related",
        "id": "x-20",
        "title": "T",
        "status": "open",
        "direction": "out",
    }
    assert c["links"][6]["direction"] == "in"
    assert doc["candidates"][2]["priority"] is None and doc["candidates"][1]["batch"] is None


def test_req137_a_fixed_data_and_keys(world, monkeypatch):
    w, _ = world
    monkeypatch.setattr(candidates, "all_dbs", lambda: ["x", "y"])
    s = {
        "expedited": [
            {"db": "x", "kind": "ticket", "id": "x-1", "since": "t"},
            {"db": "x", "kind": "bogus", "id": "x-2", "since": "t"},
            "junk",
        ],
        "candidates": {
            "v": 1,
            "at": "2026-10-18T00:00:00Z",
            "pinned": ["doctor", "gone"],
            "batches": [{"name": "doctor", "candidates": ["x-3"], "size": "S"}],
        },
    }
    doc = build(w, s).doc
    assert list(doc) == KEYS and doc["v"] == 1 and doc["now"] == "2026-10-19T09:00:00Z"
    assert doc["autonomy"] == 0
    assert doc["expedited"] == [{"db": "x", "kind": "ticket", "id": "x-1", "since": "t"}]
    assert doc["pinned"] == [
        {"name": "doctor", "candidates": ["x-3"]},
        {"name": "gone", "candidates": []},
    ]
    assert doc["previous"] == {
        "at": "2026-10-18T00:00:00Z",
        "batches": [{"name": "doctor", "candidates": ["x-3"], "size": "S"}],
    }
    assert build(w).doc["previous"] is None


def test_req144_e_autonomy_read_from_config(world, monkeypatch):
    w, _ = world
    monkeypatch.setattr(candidates.C, "candidates", {"autonomy": 2}, raising=False)
    assert build(w).doc["autonomy"] == 2
    monkeypatch.setattr(candidates.C, "candidates", "junk", raising=False)
    assert build(w).doc["autonomy"] == 0


def test_req144_e_cut_and_text():
    assert candidates._cut(None, 5) == ""
    assert candidates._cut("abc", 5) == "abc"
    assert candidates._cut("a" * 40, 20) == "a" * 6 + " [cut by orch]"
    assert input_text(RankInput({"a": "`"})) == '{\n "a": "\\u0060"\n}'


def test_req137_b_cap_holds_for_a_large_backlog(world):
    w, _ = world
    w.rows = [row(i, title="T" * 200) for i in range(1200)]
    for r in w.rows:
        w.details[r["id"]] = {"title": "T" * 200, "description": "d" * 5000, "notes": "n" * 5000}
    inp = build_input({}, NOW)
    text = input_text(inp)
    assert len(text) <= candidates.INPUT_MAX
    assert inp.doc["candidates"]
    assert len(inp.doc["omitted"]) <= candidates.OMITTED_MAX
    assert json.loads(text) == inp.doc


def test_req137_b_cap_trims_omitted_last(world, monkeypatch):
    w, _ = world
    w.rows = [row(i) for i in range(5)]
    monkeypatch.setattr(candidates, "INPUT_MAX", 400)
    inp = build_input({}, NOW)
    assert len(input_text(inp)) <= 400
    assert inp.doc["candidates"] == []


def test_req137_b_metrics_survive_non_dict_issue(world, monkeypatch):
    w, jp = world
    jp.write_text("")
    w.lines = [{"repo": "x", "ticket": "t1", "agent_s": 1}]
    monkeypatch.undo()
    monkeypatch.setattr(candidates, "all_dbs", lambda: ["x"])
    monkeypatch.setattr(candidates, "all_issues", lambda db: [])
    monkeypatch.setattr(candidates.journal, "path", lambda: jp)
    monkeypatch.setattr(candidates.journal, "read", lambda: w.lines)
    monkeypatch.setattr(candidates.specs, "change_group", lambda *a: [].get("x"))
    inp = build_input({"specs": {"x:openspec/changes/c": {"epic": "e"}}}, NOW)
    assert inp.doc["changes"][0]["state"] == "in progress"
    assert "runs" not in inp.doc["changes"][0]
