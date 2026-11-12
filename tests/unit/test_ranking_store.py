"""The ranking repository over the `candidates` section of state.json (ADR-0135, REQ-628)."""

from __future__ import annotations

import dataclasses
import json

import pytest

from beads_orch.app import candidates as cand
from beads_orch.core.units import RankingRecord, RankOpen, ShownRanking, StaleRecord
from beads_orch.platform.config import C
from beads_orch.store import ranking as store_ranking
from beads_orch.store._fields import _LOGGED, thaw
from beads_orch.store.ranking import _flat, ranking
from beads_orch.store.state import load_state, save_state


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(cand, "all_dbs", lambda: ["x", "y"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["x", "y"])
    store_ranking._warned_versions.clear()
    _LOGGED.clear()


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    return tmp_path


def _disk(st):
    return json.loads((st / "state.json").read_text(encoding="utf-8"))


BATCH = {"name": "b1", "candidates": ["x-1"], "size": "S", "blocked_by": [], "reason": "r"}

_ENTRIES = [
    {},
    {"v": 2, "pins": ["x-1"]},
    {"pins": ["x-1", "--all", "x-1"], "batches": 5},
    {"pinned": ["b1"], "batches": [BATCH]},
    {
        "at": "2026-11-01T10:00:00Z",
        "db": "x",
        "ticket": "x-9",
        "requested_at": "t",
        "batches": [BATCH, {"name": "Bad Name", "size": "S"}],
        "bug_batches": [{"name": "bb", "bugs": ["x-2"], "reason": ""}],
        "triage": [{"id": "x-3", "verdict": "design-sized", "reason": "r"}],
        "overlaps": [{"id": "x-1", "with": "x-4", "reason": ""}],
        "housekeeping": [{"type": "close", "ids": ["x-5"], "target": None, "parts": None}],
        "where": {"x-1": "x", "x-2": "gone"},
        "bug_where": {"x-2": "y", "x-3": "gone"},
        "bug_origin": {"x-2": "agent", "x-3": "other"},
        "previous": {
            "at": "t",
            "ticket": "x-8",
            "batches": [{"name": "b0", "candidates": ["x-7"]}],
        },
        "asked": ["x-1", "--bad", "x-2"],
        "applied": ["batch:b1", "bad"],
        "shown": {"ticket": "x-9", "at": "t", "keys": ["batch:b1", "bad"]},
        "open": {"db": "x", "id": "x-9", "since": "t", "trigger": "tr"},
        "done_seen": ["b", "a"],
    },
    {"open": {"db": "gone", "id": "x-9", "since": "t", "trigger": "tr"}, "db": "gone"},
]


_NORMAL = {
    "at": None,
    "db": None,
    "ticket": None,
    "requested_at": None,
    "batches": [],
    "housekeeping": [],
    "bug_batches": [],
    "triage": [],
    "overlaps": [],
    "bug_where": {},
    "bug_origin": {},
    "where": {},
    "previous": None,
    "asked": [],
    "applied": [],
    "shown": None,
    "open": None,
    "done_seen": None,
    "pins": [],
}
# What the normalised entry of each `_ENTRIES` item was before `candidates.entry` was removed,
# written out as literals so that the test does not compare the record with itself.
_EXPECTED = [
    {},
    {},
    {"pins": ["x-1"]},
    {"batches": [BATCH], "pins": ["x-1"]},
    {
        "at": "2026-11-01T10:00:00Z",
        "db": "x",
        "ticket": "x-9",
        "requested_at": "t",
        "batches": [BATCH],
        "housekeeping": [
            {"type": "close", "ids": ["x-5"], "target": None, "parts": None, "reason": ""}
        ],
        "bug_batches": [{"name": "bb", "bugs": ["x-2"], "reason": ""}],
        "triage": [{"id": "x-3", "verdict": "design-sized", "reason": "r"}],
        "overlaps": [{"id": "x-1", "with": "x-4", "reason": ""}],
        "bug_where": {"x-2": "y"},
        "bug_origin": {"x-2": "agent"},
        "where": {"x-1": "x"},
        "previous": {
            "at": "t",
            "ticket": "x-8",
            "batches": [{"name": "b0", "candidates": ["x-7"]}],
        },
        "asked": ["x-1", "x-2"],
        "applied": ["batch:b1"],
        "shown": {"ticket": "x-9", "at": "t", "keys": ["batch:b1"]},
        "open": {"db": "x", "id": "x-9", "since": "t", "trigger": "tr"},
        "done_seen": ["a", "b"],
    },
    {},
]


@pytest.mark.req("REQ-628")
@pytest.mark.parametrize("raw, expected", list(zip(_ENTRIES, _EXPECTED, strict=True)))
def test_req628_ranking_holds_the_values_of_the_entry_today(raw, expected):
    flat = _flat(ranking({"candidates": dict(raw)}).ranking())
    flat.pop("bug_step")
    assert flat == _NORMAL | expected


@pytest.mark.req("REQ-628")
def test_req628_ranking_stored():
    s = {}
    repo = ranking(s)
    rec = repo.ranking()
    assert rec == RankingRecord() and rec.version == 1
    # an absent entry takes a record at version 1, which `stored` has advanced
    stored = rec.stored(db="x", ticket="x-9", now="t0", **_empty(batches=(BATCH,)))
    with pytest.raises(StaleRecord):
        repo.put(stored)
    first = repo.put(dataclasses.replace(stored, version=1))
    assert first.version == 1 and s["candidates"]["v"] == 1
    assert s["candidates"]["record_version"] == 1 and s["candidates"]["at"] == "t0"
    nxt = repo.put(first.rank_opened(RankOpen("x", "x-9", "t1", "trigger"), ["x-1"], "t1"))
    assert nxt.version == 2 and s["candidates"]["record_version"] == 2
    assert s["candidates"]["open"] == {"db": "x", "id": "x-9", "since": "t1", "trigger": "trigger"}
    assert s["candidates"]["asked"] == ["x-1"]
    assert thaw(repo.ranking().batches) == [BATCH]
    assert repo.ranking().shown is None
    repo.put(repo.ranking().shown_set(ShownRanking("x-9", "t2", ("batch:b1",))))
    assert s["candidates"]["shown"] == {"ticket": "x-9", "at": "t2", "keys": ["batch:b1"]}


def _empty(**kw):
    out = {
        "batches": (),
        "housekeeping": (),
        "bug_batches": (),
        "triage": (),
        "overlaps": (),
        "bug_where": {},
        "bug_origin": {},
        "where": {},
    }
    return {**out, **kw}


@pytest.mark.req("REQ-628")
def test_req628_put_writes_only_changed_keys_and_keeps_unknown_ones():
    s = {"candidates": {"pins": ["x-1"], "future": {"k": 1}, "batches": [BATCH, "junk"]}}
    repo = ranking(s)
    rec = repo.ranking()
    assert thaw(rec.extra) == {"future": {"k": 1}}
    repo.put(rec.pins_set(["x-1", "x-2"]))
    assert s["candidates"] == {
        "pins": ["x-1", "x-2"],
        "future": {"k": 1},
        "batches": [BATCH, "junk"],
        "v": 1,
        "record_version": 2,
    }


@pytest.mark.req("REQ-628")
def test_req628_stale_write_refused_and_other_schema_ignored(capsys):
    s = {"candidates": {"v": 2, "pins": ["x-1"], "record_version": 5}}
    repo = ranking(s)
    rec = repo.ranking()
    assert rec == RankingRecord()
    assert "state: candidates entry of version 2 ignored" in capsys.readouterr().out
    repo.put(rec)  # an entry of another schema counts as absent
    assert s["candidates"] == {"v": 1, "record_version": 1}
    repo.put(repo.ranking().pins_set(["x-1"]))
    before = json.dumps(s, sort_keys=True)
    with pytest.raises(StaleRecord):
        repo.put(rec.pins_set(["x-2"]))
    assert json.dumps(s, sort_keys=True) == before


@pytest.mark.req("REQ-628")
def test_req628_malformed_field(capsys):
    s = {"candidates": {"batches": "x", "at": 3}}
    for _ in range(2):
        assert ranking(s).ranking().at is None
    out = capsys.readouterr().out
    assert out.count("state: candidates at malformed (int); read as default") == 1
    assert out.count("state: candidates batches malformed (str); read as default") == 1


@pytest.mark.req("REQ-628")
def test_req628_pins_merged(st):
    (st / "state.json").write_text(json.dumps({"candidates": {"record_version": 3}}), "utf-8")
    a, b = load_state(), load_state()
    ra, rb = ranking(a), ranking(b)
    ra.put(ra.ranking().stored(db="x", ticket="x-9", now="t0", **_empty(batches=(BATCH,))))
    rb.put(rb.ranking().pins_set(["x-1"]))
    save_state(a)
    save_state(b)
    disk = _disk(st)["candidates"]
    assert disk["at"] == "t0" and disk["ticket"] == "x-9"
    assert disk["pins"] == ["x-1"]
    assert disk["record_version"] == 5
