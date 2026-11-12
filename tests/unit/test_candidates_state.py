"""Unit tests for the candidates state entry (ADR-0025 Decision 5, REQ-146)."""

from __future__ import annotations

import json

import pytest

from beads_orch.app import candidates as cand
from beads_orch.app import gitops
from beads_orch.core import candidates
from beads_orch.platform.config import C
from beads_orch.store import ranking
from beads_orch.store.ranking import ranking as ranking_repo
from beads_orch.store.state import load_state, save_state

from .ranking_view import record, view


@pytest.fixture(autouse=True)
def dbs(monkeypatch):
    monkeypatch.setattr(cand, "all_dbs", lambda: ["x", "y"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["x", "y"])
    ranking._warned_versions.clear()


def test_req146_a_defaults():
    for s in ({}, {"candidates": "x"}, {"candidates": {"batches": {}}}, "junk", None):
        e = view(s)
        assert e["v"] == 1 and e["batches"] == [] and e["where"] == {} and e["open"] is None
        assert e["done_seen"] is None and e["shown"] is None and e["previous"] is None


def test_req146_a_version_logged_once(monkeypatch):
    msgs = []
    monkeypatch.setattr(ranking, "log", msgs.append)
    s = {"candidates": {"v": 2, "pins": ["x-1"]}}
    assert view(s)["pinned"] == []
    view(s)
    assert msgs == ["state: candidates entry of version 2 ignored"]


def test_req146_a_bad_field_keeps_others():
    e = view({"candidates": {"pins": ["x-1"], "batches": 5}})
    assert e["pinned"] == ["x-1"] and e["batches"] == []


def test_req146_c_bad_items_skipped():
    raw = {
        "batches": [
            {"name": "role:x", "size": "S"},
            {
                "name": "ok",
                "size": "M",
                "candidates": ["--all", "x-1", 3],
                "blocked_by": "q",
                "reason": 4,
            },
            {"name": "nosize", "size": "XXL"},
            "str",
        ],
        "housekeeping": [
            {"type": "merge", "ids": ["x-1", "-h"], "target": 5, "parts": ["a", 1], "reason": "r"},
            {"type": "link", "ids": "no"},
            {"type": "bogus", "ids": []},
            7,
            {"type": "split", "ids": [], "parts": "p"},
        ],
        "where": {"x-1": "nope", "x-2": "x", "-b": "x", "x-3": 4},
        "shown": {"ticket": "t", "at": 5, "keys": ["rm -rf", "batch:a", "hk:3", 9]},
        "open": {"db": "nope", "id": "x-1", "since": "s", "trigger": "t"},
        "previous": {
            "at": "a",
            "ticket": "t",
            "batches": [{"name": "a", "candidates": ["x-1", "-z"]}, {"name": "B"}, 1],
        },
        "applied": ["batch:a", "hk:01", 3],
        "pins": ["x-1", "B b", 1, "x-1"],
    }
    e = view({"candidates": raw})
    assert [b["name"] for b in e["batches"]] == ["ok"]
    assert e["batches"][0]["candidates"] == ["x-1"]
    assert e["batches"][0]["blocked_by"] == [] and e["batches"][0]["reason"] == ""
    hk = e["housekeeping"]
    assert hk[0] == {"type": "merge", "ids": ["x-1"], "target": None, "parts": ["a"], "reason": "r"}
    assert hk[1]["parts"] is None and len(hk) == 2
    assert e["where"] == {"x-2": "x"}
    assert e["shown"] == {"ticket": "t", "at": None, "keys": ["batch:a", "hk:3"]}
    assert e["open"] is None
    assert e["previous"]["batches"] == [{"name": "a", "candidates": ["x-1"]}]
    assert e["applied"] == ["batch:a"] and e["pinned"] == ["x-1"]


def test_req146_a_good_open_shown_previous():
    raw = {
        "open": {"db": "y", "id": "y-1", "since": "s", "trigger": "t"},
        "shown": {"ticket": "t", "at": "now", "keys": "no"},
        "previous": {"batches": "no"},
    }
    e = view({"candidates": raw})
    assert e["open"]["db"] == "y" and e["shown"] == {"ticket": "t", "at": "now", "keys": []}
    assert e["previous"] is None
    assert (
        view({"candidates": {"open": {"db": "x", "id": "x-1", "since": 1, "trigger": "t"}}})["open"]
        is None
    )
    assert view({"candidates": {"open": 3}})["open"] is None
    assert view({"candidates": {"shown": {"ticket": 1}}})["shown"] is None


def test_req146_a_no_aliasing():
    raw = {"pins": ["x-1"], "where": {"x-1": "x"}}
    e = view({"candidates": raw})
    e["pinned"].append("x-2")
    e["where"]["x-9"] = "x"
    assert raw == {"pins": ["x-1"], "where": {"x-1": "x"}}


def test_done_seen_distinguishes_none_empty_sorted():
    assert view({"candidates": {}})["done_seen"] is None
    assert view({"candidates": {"done_seen": []}})["done_seen"] == []
    assert view({"candidates": {"done_seen": ["b", "a", 1]}})["done_seen"] == ["a", "b"]


def test_id_ok_and_pattern():
    assert candidates.id_ok("x-1") and candidates.id_ok("x-1.2")
    for bad in ("-h", "a b", "", "a" * 201, 5):
        assert not candidates.id_ok(bad)
    assert candidates.ID_RE.pattern == gitops._ID_OK.pattern


def test_open_where_drops_ambiguous_ids():
    rows = [
        {"id": "x-1", "db": "x"},
        {"id": "x-1", "db": "y"},
        {"id": "x-2", "db": "x"},
        {"id": "x-2", "db": "x"},
        {"id": "-b", "db": "x"},
        {"id": "x-3", "db": 3},
        "junk",
    ]
    assert cand.open_where(candidates.RankInput({"candidates": rows})) == {"x-2": "x"}
    assert cand.open_where(candidates.RankInput({})) == {}


def test_iso():
    from datetime import UTC, datetime

    assert cand.iso(datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)) == "2026-01-02T03:04:05Z"


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    return tmp_path


def test_candidates_merge_per_field(st):
    s0 = load_state()
    s0["candidates"] = {"v": 1, "pinned": [], "batches": []}
    save_state(s0)
    s1, s2 = load_state(), load_state()
    s1["candidates"]["pinned"] = ["a"]
    s2["candidates"]["batches"] = [{"name": "b", "size": "S"}]
    save_state(s1)
    save_state(s2)
    disk = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert disk["candidates"]["pinned"] == ["a"]
    assert disk["candidates"]["batches"] == [{"name": "b", "size": "S"}]


def test_state_without_candidates_loads_and_saves(st):
    (st / "state.json").write_text(json.dumps({"tickets": {"k": {"v": 1}}}), encoding="utf-8")
    s = load_state()
    assert view(s)["batches"] == []
    save_state(s)
    disk = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert disk["tickets"] == {"k": {"v": 1}}
    assert not disk.get("candidates")


def test_req146_c_target_ticket_db_must_be_valid(monkeypatch):
    raw = {
        "db": "nope",
        "ticket": "-h",
        "housekeeping": [{"type": "merge", "ids": ["x-1"], "target": "--all"}],
        "shown": {"ticket": "-h", "keys": []},
        "previous": {"ticket": "-h", "batches": []},
    }
    e = view({"candidates": raw})
    assert e["db"] is None and e["ticket"] is None
    assert e["housekeeping"][0]["target"] is None
    assert e["shown"] is None and e["previous"]["ticket"] is None


def test_req146_a_version_true_and_unloaded_config(monkeypatch):
    assert view({"candidates": {"v": True, "pinned": ["a"]}})["pinned"] == []

    def boom():
        raise AttributeError("system")

    monkeypatch.setattr(cand, "all_dbs", boom)
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", boom)
    assert view({"candidates": {"db": "x", "where": {"x-1": "x"}}})["where"] == {}


def _b(name, *ids):
    return {
        "name": name,
        "candidates": list(ids or ["x-1"]),
        "size": "S",
        "blocked_by": [],
        "reason": "r",
    }


def _rank(*names):
    return cand.Ranking([_b(n) for n in names], [], {})


def test_diff_lines_word_for_word():
    prev = [{"name": n} for n in ("a", "b", "c", "d")]
    new = [{"name": n} for n in ("c", "b", "e", "a")]
    assert candidates.diff(prev, new) == [
        "candidates: batch c moved up 3 → 1",
        "candidates: batch e new at 3",
        "candidates: batch a moved down 1 → 4",
        "candidates: batch d gone (was 4)",
    ]
    assert candidates.diff(prev, prev) == ["candidates: no batch moved"]


def test_store_first_and_second(monkeypatch):
    from datetime import UTC, datetime

    monkeypatch.setattr(cand, "all_dbs", lambda: ["x"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["x"])
    s: dict = {}
    t1 = datetime(2026, 1, 1, tzinfo=UTC)
    lines = cand.store(s, "x", "x-1", _rank("a", "b"), t1)
    assert lines == ["candidates: ranking x-1 stored: 2 batches, 0 proposals"]
    assert s["candidates"].get("previous") is None
    s["candidates"].update(
        applied=["batch:a"],
        pins=["x-1"],
        shown={"ticket": "x-1", "keys": []},
        open=[],
        requested_at="2026-01-01T00:00:00Z",
        done_seen=["x-2"],
    )
    keep = {
        k: json.loads(json.dumps(s["candidates"][k]))
        for k in ("pins", "shown", "open", "requested_at", "done_seen")
    }
    t2 = datetime(2026, 1, 2, tzinfo=UTC)
    lines = cand.store(s, "x", "x-3", _rank("b", "a"), t2)
    e = s["candidates"]
    assert e["previous"] == {
        "at": "2026-01-01T00:00:00Z",
        "ticket": "x-1",
        "batches": [{"name": "a", "candidates": ["x-1"]}, {"name": "b", "candidates": ["x-1"]}],
    }
    assert e["applied"] == [] and e["at"] == "2026-01-02T00:00:00Z" and e["ticket"] == "x-3"
    assert {k: e[k] for k in keep} == keep
    assert lines[1:] == [
        "candidates: batch b moved up 2 → 1",
        "candidates: batch a moved down 1 → 2",
    ]


def test_store_replaces_non_dict_entry():
    from datetime import UTC, datetime

    s = {"candidates": "junk"}
    cand.store(s, "x", "x-1", _rank("a"), datetime(2026, 1, 1, tzinfo=UTC))
    assert s["candidates"]["batches"][0]["name"] == "a"


def test_req144_c_missing_pin_is_logged(monkeypatch):
    from datetime import UTC, datetime

    monkeypatch.setattr(cand, "all_dbs", lambda: ["x"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["x"])
    s = {"candidates": {"pins": ["x-7", "x-1"]}}
    lines = cand.store(s, "x", "x-9", _rank("a"), datetime(2026, 1, 1, tzinfo=UTC))
    assert lines[-1] == "candidates: pinned candidate x-7 is not in ranking x-9"
    assert len(lines) == 2
    assert s["candidates"]["pins"] == ["x-7", "x-1"]


@pytest.mark.parametrize(
    "raw",
    [
        "x",
        5,
        None,
        [],
        {"v": 2},
        {"v": "1"},
        {"batches": {}},
        {"pins": ["x-1"], "batches": 5},
        {"batches": ["x", 3, None, ["a"]]},
        {"housekeeping": [[1], "x", None, 5]},
        {"housekeeping": [{"type": "merge", "ids": [1]}, [1]]},
    ],
)
def test_req146_a_malformed_entries_never_raise(raw):
    e = view({"candidates": raw})
    assert e["v"] == 1 and e["batches"] == [] and e["where"] == {}
    assert e["shown"] is None and e["open"] is None and e["applied"] == []
    assert all(p["type"] in ("merge", "link", "close", "split") for p in e["housekeeping"])
    assert cand.rows(record(e), []) == [] or all(
        r.key.startswith("hk:") for r in cand.rows(record(e), [])
    )


def test_req146_a_non_dict_state_and_entry_keeps_valid_pinned():
    for s in (None, "s", 3, [], {"candidates": [1]}):
        assert view(s)["pinned"] == []
    e = view({"candidates": {"pins": ["x-1"], "batches": 5}})
    assert e["pinned"] == ["x-1"] and e["batches"] == []


def test_req146_a_unknown_version_logged_once_per_process(monkeypatch):
    msgs = []
    monkeypatch.setattr(ranking, "log", msgs.append)
    for _ in range(3):
        assert view({"candidates": {"v": 2}})["batches"] == []
    assert msgs == ["state: candidates entry of version 2 ignored"]
    assert view({"candidates": {"v": 1, "pins": ["x-1"]}})["pinned"] == ["x-1"]
    assert len(msgs) == 1


def test_req146_b_candidates_joins_dict_sections():
    from beads_orch.store import state

    assert "candidates" in state._DICT_SECTIONS


def test_req146_b_previous_release_state_round_trips_without_candidates(st):
    old = {"tickets": {"k": {"v": 1}}, "reviews": {}, "paused": {}}
    (st / "state.json").write_text(json.dumps(old), encoding="utf-8")
    s = load_state()
    assert "candidates" not in s or not s["candidates"]
    assert view(s)["batches"] == []
    assert "candidates" not in s or not s["candidates"]
    save_state(s)
    disk = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert "candidates" not in disk or not disk["candidates"]
    assert disk["tickets"] == {"k": {"v": 1}}


def test_req146_c_forged_entry_reaches_neither_entry_nor_rows():
    raw = {
        "v": 1,
        "ticket": "x-41",
        "batches": [
            {"name": "role:x", "candidates": ["x-1"], "size": "S"},
            {"name": "good", "candidates": ["--all", "x-2", "-x"], "size": "S"},
        ],
        "housekeeping": [{"type": "close", "ids": ["--all", "x-3"], "target": "-x"}],
        "where": {"x-1": "nope", "x-2": "x", "--all": "x", "-x": "y", "x-3": "x"},
        "shown": {
            "ticket": "x-41",
            "at": "t",
            "keys": ["rm -rf", "batch:-x", "hk:01", "batch:good"],
        },
    }
    e = view({"candidates": raw})
    assert [b["name"] for b in e["batches"]] == ["good"]
    assert e["batches"][0]["candidates"] == ["x-2"]
    assert e["housekeeping"][0]["ids"] == ["x-3"] and e["housekeeping"][0]["target"] is None
    assert e["where"] == {"x-2": "x", "x-3": "x"}
    assert e["shown"]["keys"] == ["batch:good"]
    text = json.dumps([(r.key, r.item) for r in cand.rows(record(e), [])])
    for bad in ("role:x", "--all", "-x", "rm -rf", "nope", "hk:01"):
        assert bad not in text
    assert [r.key for r in cand.rows(record(e), [])] == ["batch:good", "hk:0"]


def _iss(**kw):
    return {"id": "x-1", "status": "open", "labels": ["openspec-candidate"], **kw}


@pytest.mark.parametrize(
    ("issues", "want"),
    [
        ([_iss()], None),
        ([_iss(labels=["openspec-candidate", "needs-human"])], None),
        ([_iss(issue_type="epic")], None),
        ([_iss(status="closed")], "closed"),
        ([_iss(labels=[])], "not a candidate"),
        ([_iss(labels=["openspec-candidate", "role:worker"])], "not a candidate"),
        ([], "not found"),
        ([_iss(id="x-2")], "not found"),
        ([_iss(status="closed"), _iss()], None),
    ],
)
def test_req293_pin_spent(issues, want):
    assert cand.pin_spent("x-1", issues) == want


def test_req293_drop_pins():
    s = {"candidates": {"v": 1, "pins": ["x-3", "x-7", "x-9"], "pinned": ["junk"]}}
    got = cand.drop_pins(s, [("x-7", "closed"), ("x-5", "closed")])
    assert got == ["candidates: pin of x-7 used up (closed)"]
    assert s["candidates"]["pins"] == ["x-3", "x-9"]
    assert s["candidates"]["pinned"] == [] and s["candidates"]["v"] == 1
    before = json.dumps(s)
    assert cand.drop_pins(s, [("x-5", "closed")]) == []
    assert json.dumps(s) == before
    legacy = {
        "candidates": {
            "pinned": ["doctor"],
            "batches": [{"name": "doctor", "candidates": ["x-1", "x-2"], "size": "S"}],
        }
    }
    assert cand.drop_pins(legacy, [("x-1", "not found")]) == [
        "candidates: pin of x-1 used up (not found)"
    ]
    assert legacy["candidates"]["pins"] == ["x-2"] and legacy["candidates"]["pinned"] == []


def test_req293_hostile_pins_never_reach_issue_or_the_log(monkeypatch):
    from beads_orch.app.cli import candidates as cli_candidates

    seen = []

    def issue(db, tid):
        seen.append((db, tid))
        return {"id": tid, "status": "closed", "labels": ["openspec-candidate"]}

    monkeypatch.setattr("beads_orch.app.cli.parser.all_dbs", lambda: ["x", "y"])
    monkeypatch.setattr("beads_orch.app.cli.checks.all_dbs", lambda: ["x", "y"])
    monkeypatch.setattr("beads_orch.app.cli.show.all_dbs", lambda: ["x", "y"])
    monkeypatch.setattr("beads_orch.app.cli.pipeline.all_dbs", lambda: ["x", "y"])
    monkeypatch.setattr("beads_orch.app.cli.candidates.all_dbs", lambda: ["x", "y"])
    monkeypatch.setattr("beads_orch.app.cli.control.all_dbs", lambda: ["x", "y"])
    monkeypatch.setattr("beads_orch.app.cli.status.all_dbs", lambda: ["x", "y"])
    monkeypatch.setattr("beads_orch.app.cli.checks.issue", issue)
    monkeypatch.setattr("beads_orch.app.cli.show.issue", issue)
    monkeypatch.setattr("beads_orch.app.cli.pipeline.issue", issue)
    monkeypatch.setattr("beads_orch.app.cli.candidates.issue", issue)
    monkeypatch.setattr("beads_orch.app.cli.approve.issue", issue)
    monkeypatch.setattr("beads_orch.app.cli.questions.issue", issue)
    s = {"candidates": {"v": 1, "pins": ["-h", "x-1;rm", "x 2", "x-3"]}}
    spent = cli_candidates._spent_pins(ranking_repo(s).ranking())
    assert spent == [("x-3", "closed")]
    assert seen == [("x", "x-3"), ("y", "x-3")]
    hostile = [(c, "closed") for c in ("-h", "x-1;rm", "x 2")]
    lines = cand.drop_pins(s, hostile + spent)
    assert lines == ["candidates: pin of x-3 used up (closed)"]
    assert s["candidates"]["pins"] == []
    assert not any(bad in "\n".join(lines) for bad in ("-h", ";rm", "x 2"))


def test_req293_drop_pins_keeps_order_and_is_idempotent():
    s = {"candidates": {"v": 1, "pins": ["x-1", "x-2", "x-3"]}}
    spent = [("x-2", "closed")]
    assert cand.drop_pins(s, spent) == ["candidates: pin of x-2 used up (closed)"]
    assert s["candidates"]["pins"] == ["x-1", "x-3"]
    assert cand.drop_pins(s, spent) == []
    assert s["candidates"]["pins"] == ["x-1", "x-3"]


def test_req293_view_keeps_pin_open_in_another_repo(monkeypatch):
    from beads_orch.app.cli import candidates as cli_candidates

    by_db = {
        "x": {"id": "x-1", "status": "closed", "labels": ["openspec-candidate"]},
        "y": {"id": "x-1", "status": "open", "labels": ["openspec-candidate"]},
    }
    monkeypatch.setattr("beads_orch.app.cli.parser.all_dbs", lambda: ["x", "y"])
    monkeypatch.setattr("beads_orch.app.cli.checks.all_dbs", lambda: ["x", "y"])
    monkeypatch.setattr("beads_orch.app.cli.show.all_dbs", lambda: ["x", "y"])
    monkeypatch.setattr("beads_orch.app.cli.pipeline.all_dbs", lambda: ["x", "y"])
    monkeypatch.setattr("beads_orch.app.cli.candidates.all_dbs", lambda: ["x", "y"])
    monkeypatch.setattr("beads_orch.app.cli.control.all_dbs", lambda: ["x", "y"])
    monkeypatch.setattr("beads_orch.app.cli.status.all_dbs", lambda: ["x", "y"])
    monkeypatch.setattr("beads_orch.app.cli.checks.issue", lambda db, tid: by_db[db])
    monkeypatch.setattr("beads_orch.app.cli.show.issue", lambda db, tid: by_db[db])
    monkeypatch.setattr("beads_orch.app.cli.pipeline.issue", lambda db, tid: by_db[db])
    monkeypatch.setattr("beads_orch.app.cli.candidates.issue", lambda db, tid: by_db[db])
    monkeypatch.setattr("beads_orch.app.cli.approve.issue", lambda db, tid: by_db[db])
    monkeypatch.setattr("beads_orch.app.cli.questions.issue", lambda db, tid: by_db[db])
    e = view({"candidates": {"v": 1, "pins": ["x-1"]}})
    assert cli_candidates._spent_pins(record(e)) == []


def test_old_entry_reads_new_fields_as_empty():
    e = view({"candidates": {"batches": [], "housekeeping": []}})
    assert e["bug_batches"] == [] and e["triage"] == [] and e["overlaps"] == []
    assert e["bug_where"] == {}


def test_store_and_entry_round_trip_of_bug_fields(monkeypatch):
    from datetime import UTC, datetime

    monkeypatch.setattr(cand, "all_dbs", lambda: ["x"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["x"])
    s: dict = {}
    r = cand.Ranking(
        [_b("a")],
        [],
        {"x-1": "x"},
        [{"name": "gate-bugs", "bugs": ["x-7", "x-9"], "reason": "r"}],
        [{"id": "x-8", "verdict": "design-sized", "reason": "r"}],
        [{"id": "x-7", "with": "x-1", "reason": "r"}],
        {"x-7": "x", "x-8": "x", "x-9": "x"},
    )
    t1 = datetime(2026, 1, 1, tzinfo=UTC)
    lines = cand.store(s, "x", "x-1", r, t1)
    assert lines == [
        "candidates: ranking x-1 stored: 1 batches, 1 bug batches, 1 verdicts, 0 proposals"
    ]
    e = view(json.loads(json.dumps(s)))
    assert e["bug_batches"] == r.bug_batches and e["triage"] == r.triage
    assert e["overlaps"] == r.overlaps and e["bug_where"] == r.bug_where
    r2 = cand.Ranking([_b("a")], [], {}, [{"name": "other", "bugs": ["x-7", "x-9"], "reason": ""}])
    lines = cand.store(s, "x", "x-2", r2, datetime(2026, 1, 2, tzinfo=UTC))
    assert "candidates: bug batch other new at 1" in lines
    assert "candidates: bug batch gate-bugs gone (was 1)" in lines


def test_store_keeps_only_known_databases_in_the_bug_repo_map(monkeypatch):
    from datetime import UTC, datetime

    monkeypatch.setattr(cand, "all_dbs", lambda: ["x"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["x"])
    s: dict = {}
    r = cand.Ranking([_b("a")], [], {"x-1": "x"}, bug_where={"x-7": "x", "x-8": "zz"})
    lines = cand.store(
        s, "x", "x-1", r, datetime(2026, 1, 1, tzinfo=UTC), {"x-7": "human", "x-8": "human"}
    )
    e = view(s)
    assert e["bug_where"] == {"x-7": "x"}
    assert e["bug_origin"] == {"x-7": "human"}
    assert lines[-1] == (
        "candidates: ranking x-1: 0 candidates and 1 bugs have an unknown repo (not stored): x-8"
    )


def test_entry_drops_malformed_bug_items():
    raw = {
        "bug_batches": [1, {"name": "BAD"}, {"name": "ok", "bugs": ["x-1", 5]}],
        "triage": [{"id": "x-1", "verdict": "urgent"}, {"id": "x-2", "verdict": "design-sized"}],
        "overlaps": [{"id": "x-1"}, {"id": "x-1", "with": "x-2"}],
        "bug_where": {"x-1": "x", "x-2": "zz", "bad id": "x"},
    }
    e = view({"candidates": raw})
    assert e["bug_batches"] == [{"name": "ok", "bugs": ["x-1"], "reason": ""}]
    assert [t["id"] for t in e["triage"]] == ["x-2"]
    assert e["overlaps"] == [{"id": "x-1", "with": "x-2", "reason": ""}]
    assert e["bug_where"] == {"x-1": "x"}


def test_req552_asked_defaults_empty_drops_bad_ids_and_keeps_the_last_200():
    assert view({})["asked"] == []
    assert view({"candidates": {"asked": "x"}})["asked"] == []
    assert view({"candidates": {"asked": ["x-1", "--all", 3, "x-2"]}})["asked"] == [
        "x-1",
        "x-2",
    ]
    many = [f"x-{n}" for n in range(250)]
    assert view({"candidates": {"asked": many}})["asked"] == many[-200:]


@pytest.mark.parametrize("asked", [5, None, {"c-1": 1}, ("c-1",), True])
def test_req552_asked_that_is_not_a_list_reads_as_empty(asked):
    assert view({"candidates": {"asked": asked}})["asked"] == []


def test_req552_asked_drops_non_strings_and_bad_ids_keeping_order():
    raw = ["c-1", 5, None, ["c-2"], {"a": 1}, "c-1\nx", "c-" + "9" * 300, "$(id)", "--x", "c-3", ""]
    assert view({"candidates": {"asked": raw}})["asked"] == ["c-1", "c-3"]


def test_req552_asked_of_1000_ids_keeps_the_last_200():
    ids = [f"c-{n}" for n in range(1000)]
    got = view({"candidates": {"asked": ids}})["asked"]
    assert got == ids[-200:] and len(got) == candidates.ASKED_MAX == 200
    mixed = [x for i in ids for x in (i, 7, "bad id")]
    got = view({"candidates": {"asked": mixed}})["asked"]
    assert got == ids[-200:] and all(candidates.id_ok(x) for x in got)
