"""The run repository over the pipeline sections of state.json (ADR-0135, REQ-625 to REQ-629)."""

from __future__ import annotations

import json

import pytest

from beads_orch.core.units import (
    PipelineRunRecord,
    ProposalRecord,
    ReleaseRunRecord,
    ReleaseTrigger,
    RunRequest,
    RunState,
    StaleRecord,
)
from beads_orch.platform.config import C
from beads_orch.store import runs as runs_mod
from beads_orch.store._fields import _LOGGED, thaw
from beads_orch.store.runs import runs, stored
from beads_orch.store.state import load_state, save_state

from . import frozen_pipeline as frozen

DB = "db"
SHA = "a" * 40


@pytest.fixture(autouse=True)
def _fresh_log_sets():
    _LOGGED.clear()
    runs_mod._WARNED_VERSION.clear()


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    return tmp_path


def _disk(st):
    return json.loads((st / "state.json").read_text(encoding="utf-8"))


def _older_orch():
    """A state.json as an orch without `record_version` wrote it."""
    return {
        "pipeline": {
            DB: {
                "v": 1,
                "seen": ["a", "b"],
                "queue": ["q"],
                "run": "r1",
                "steps": ["a", "b", "c"],
                "index": 1,
                "state": "running",
                "since": "2026-11-01T10:00:00+00:00",
                "message": "ok",
                "batch": "bt",
                "paused": True,
                "proposed": [
                    {"change": "c", "candidates": ["x-1"], "ticket": "p-1", "change_ticket": None}
                ],
                "in_flight": [
                    {
                        "name": "chg",
                        "key": "db:openspec/changes/chg",
                        "change_ticket": None,
                        "plan": "t-1",
                        "run": "0123456789ab",
                    }
                ],
                "slot_wait": {"priority": 2, "since": "2026-11-01T10:00:00Z"},
                "data": {"a": {"k": 1}},
            }
        },
        "release_pipeline": {
            DB: {
                "v": 1,
                "run": "r9",
                "steps": ["x"],
                "index": 0,
                "state": "running",
                "pending": {"by": ["s2", "s1"], "at": "t"},
                "by": ["s0"],
                "last": {"version": "1.3.0"},
            }
        },
    }


def _entry(**kw):
    base = {"v": 1, "run": "r1", "steps": ["a", "b", "c"], "index": 0, "state": "running"}
    return {**base, **kw}


@pytest.mark.req("REQ-625")
def test_req625_kinds_from_sections():
    s = _older_orch()
    repo = runs(s)
    p, r = repo.run("pipeline", DB), repo.run("release", DB)
    assert isinstance(p, PipelineRunRecord) and not isinstance(p, ReleaseRunRecord)
    assert isinstance(r, ReleaseRunRecord)
    assert p.run_state is RunState.RUNNING and p.steps == ("a", "b", "c") and p.index == 1
    assert p.seen == ("a", "b") and p.is_paused and p.in_flight[0].plan == "t-1"
    assert p.history == (ProposalRecord(change="c", candidates=("x-1",), ticket="p-1"),)
    assert p.slot_wait is not None and p.slot_wait.priority == 2
    assert r.pending is not None and r.pending.by == ("s1", "s2") and r.by == ("s0",)
    assert r.last == {"version": "1.3.0"}


@pytest.mark.req("REQ-625")
def test_req625_unknown_field_kept():
    s = {"pipeline": {DB: _entry(future={"k": [1]})}}
    repo = runs(s)
    rec = repo.run("pipeline", DB)
    assert thaw(rec.extra) == {"future": {"k": [1]}}
    repo.put(rec.evolve(index=1))
    assert s["pipeline"][DB]["future"] == {"k": [1]}


@pytest.mark.req("REQ-625")
def test_req625_malformed_field(capsys):
    s = {"pipeline": {DB: _entry(paused="yes")}}
    for _ in range(2):
        assert runs(s).run("pipeline", DB).is_paused is False
    out = capsys.readouterr().out
    assert out.count("state: pipeline:db paused malformed (str); read as default") == 1
    runs({"release_pipeline": {DB: _entry(installed=3)}}).run("release", DB)
    assert "state: release_pipeline:db installed malformed (int); read as default" in (
        capsys.readouterr().out
    )


@pytest.mark.req("REQ-625")
def test_req625_entry_of_another_schema_ignored(capsys):
    s = {"pipeline": {DB: _entry(v=2)}}
    for _ in range(2):
        rec = runs(s).run("pipeline", DB)
        assert rec == PipelineRunRecord(db=DB) and rec.version == 1
    assert capsys.readouterr().out.count("pipeline: entry of db of version 2 ignored") == 1


@pytest.mark.req("REQ-626")
def test_req626_malformed_steps_hold_the_run():
    s = {"pipeline": {DB: _entry(steps="propose")}}
    rec = runs(s).run("pipeline", DB)
    assert rec.run_state is RunState.HELD
    assert rec.hold is not None and rec.hold.reason == "state entry malformed: steps"


@pytest.mark.req("REQ-627")
def test_req627_write_advances_the_version():
    s = {"pipeline": {DB: _entry(record_version=3)}}
    repo = runs(s)
    rec = repo.run("pipeline", DB)
    assert rec.version == 3
    out = repo.put(rec.evolve(index=1))
    assert out.version == 4 and out.index == 1
    assert s["pipeline"][DB]["index"] == 1
    assert s["pipeline"][DB]["record_version"] == 4 and s["pipeline"][DB]["v"] == 1
    assert "schema" not in s["pipeline"][DB]


@pytest.mark.req("REQ-627")
def test_req627_first_write_is_version_one():
    s = {}
    repo = runs(s)
    first = repo.put(PipelineRunRecord(db=DB))
    assert first.version == 1 and s["pipeline"][DB]["record_version"] == 1
    with pytest.raises(StaleRecord):
        repo.put(PipelineRunRecord(db=DB))


@pytest.mark.req("REQ-627")
def test_req627_stale_write_refused():
    s = {"pipeline": {DB: _entry(record_version=3)}}
    repo = runs(s)
    rec = repo.run("pipeline", DB)
    repo.put(rec.evolve(index=1))
    before = json.dumps(s, sort_keys=True)
    with pytest.raises(StaleRecord):
        repo.put(rec.evolve(index=2))
    assert json.dumps(s, sort_keys=True) == before


@pytest.mark.req("REQ-627")
def test_req627_requests_in_key_order_and_dropped():
    s = {}
    repo = runs(s)
    k1 = repo.add_request("pipeline", RunRequest("", DB, "start", "t1", batch="b1"))
    k2 = repo.add_request("pipeline", RunRequest("", DB, "skip", "t2", step="a"))
    repo.add_request("pipeline", RunRequest("", "other", "pause", "t3"))
    got = list(repo.requests("pipeline", DB))
    assert [x.key for x in got] == sorted([k1, k2])
    assert {x.action for x in got} == {"start", "skip"}
    assert list(repo.requests("release", DB)) == []
    repo.drop_request("pipeline", k1)
    assert [x.key for x in repo.requests("pipeline", DB)] == [k2]


@pytest.mark.req("REQ-627")
def test_req627_requests_cover_every_key_as_stored():
    s = {
        "pipeline_requests": {
            f"{DB}:1": "not a dict",
            f"{DB}:2": {"action": "pause", "at": "t", "batch": 5, "step": ["x"]},
            f"{DB}:3": {"db": 7, "action": ["pause"], "at": None},
            "other:1": {"db": DB, "action": "pause", "at": "t"},
        }
    }
    got = list(runs(s).requests("pipeline", DB))
    assert [x.key for x in got] == [f"{DB}:1", f"{DB}:2", f"{DB}:3"]
    assert [(x.db, x.action, x.at, x.batch, x.step) for x in got] == [
        ("", "", "", None, None),  # the repo is not put in place of a missing db
        ("", "pause", "t", "", ""),  # a wrong type reads as "", which no check accepts
        ("", "", "", None, None),
    ]


@pytest.mark.req("REQ-627")
def test_req627_trigger_at_most_once():
    s = {}
    repo = runs(s)
    t = ReleaseTrigger(db=DB, source="x-1", after=None, at="t")
    assert repo.add_trigger(t) is True
    assert repo.add_trigger(t) is False
    assert list(repo.triggers(DB)) == [t]
    repo.drop_trigger(f"{DB}:x-1")
    assert list(repo.triggers(DB)) == []
    assert repo.add_trigger(t) is False  # the source is remembered in release_requested
    # the step trigger-release: no memory, written again once dropped
    run = ReleaseTrigger(db=DB, source="run:r1", after=None, at="t")
    assert repo.add_trigger(run, once=False) is True
    assert repo.add_trigger(run, once=False) is False
    assert "db:run:r1" not in s["release_requested"]


@pytest.mark.req("REQ-629")
def test_req629_state_of_an_older_orch(st):
    (st / "state.json").write_text(json.dumps(_older_orch()), encoding="utf-8")
    s = load_state()
    repo = runs(s)
    rec = repo.run("pipeline", DB)
    assert rec.version == 1
    repo.put(rec.evolve(index=2))
    save_state(s)
    disk = _disk(st)
    old = _older_orch()["pipeline"][DB]
    assert disk["pipeline"][DB]["record_version"] == 2
    assert {k: v for k, v in disk["pipeline"][DB].items() if k in old} == {**old, "index": 2}
    assert disk["release_pipeline"] == _older_orch()["release_pipeline"]


@pytest.mark.req("REQ-629")
def test_req629_release_version_kept():
    s = {"pipeline": {DB: _entry(version="1.4.0", tag="v1.4.0")}}
    repo = runs(s)
    rec = repo.run("pipeline", DB)
    assert rec.release_version == "1.4.0" and rec.tag == "v1.4.0"
    repo.put(rec.evolve(index=1))
    assert s["pipeline"][DB]["version"] == "1.4.0" and s["pipeline"][DB]["tag"] == "v1.4.0"
    assert s["pipeline"][DB]["record_version"] == 2


@pytest.mark.req("REQ-629")
def test_req629_whole_entry_merge_counts_both_writes(st, capsys):
    (st / "state.json").write_text(
        json.dumps({"pipeline": {DB: _entry(record_version=3)}}), encoding="utf-8"
    )
    a, b = load_state(), load_state()
    ra, rb = runs(a), runs(b)
    ra.put(ra.run("pipeline", DB).evolve(index=1))
    rb.put(rb.run("pipeline", DB).evolve(index=2))
    save_state(a)
    assert _disk(st)["pipeline"][DB]["record_version"] == 4
    save_state(b)
    disk = _disk(st)["pipeline"][DB]
    assert "state: WARNING pipeline['db'] changed on disk" in capsys.readouterr().out
    assert disk["record_version"] == 5 and disk["index"] == 2
    assert b["pipeline"][DB]["record_version"] == 5


@pytest.mark.req("REQ-629")
def test_req629_migrate_unreleased_moves_records():
    doc = {
        "pipeline": {
            DB: {
                "unreleased": [{"ticket": "t-1", "name": "chg", "commit": SHA}, "bad"],
                "steps": ["follow-up"],
                "index": 0,
                "name": "run",
                "commit": SHA,
            }
        }
    }
    out, n = runs_mod.migrate_unreleased(doc)
    assert n == 2 and out["pipeline"][DB]["unreleased"] == []
    assert f"{DB}:chg@{SHA}" in out["follow_ups"] and "follow_ups_migrated" in out
    assert runs_mod.migrate_unreleased(out)[1] is None


_ROWS = [
    {},
    {
        "state": "waiting",
        "steps": ["a", "b"],
        "index": 2,
        "message": "x\ny\x1b",
        "seen": ["b", "a"],
    },
    {"hold": {"ticket": "--all", "step": "a", "index": 0, "since": "t", "reason": "r"}},
    {"close_check": {"ticket": "t-1", "state": "confirmed"}, "ticket": "t-2", "change_ticket": "c"},
    {"proposal": {"ticket": "p-1", "change": "c", "folder": "f", "candidates": ["x"]}},
    {"release": {"version": "1"}, "restart": {"from_pid": 3, "at": "t"}, "installed": True},
    {"paused": "yes", "early": True, "skipped_propose": 1, "nothing_released": True},
    {"proposed": [{"change": "c", "candidates": ["a", "--x"]}, "bad"], "data": {"a": {"k": 1}}},
    {"data": {"a": 1}, "state": "running", "steps": "x"},
    {"state": "running", "steps": ["a"], "index": 5},
    {"state": "gone"},
    {
        "parked": [
            {
                "run": "r",
                "batch": "bt",
                "proposal": {"ticket": "p-1", "change": "c", "folder": "f", "candidates": []},
                "change_ticket": None,
                "at": "t",
            },
            {"run": "r", "batch": "Bad Name"},
        ],
        "unreleased": [{"ticket": "t-1", "name": "chg", "run": "0123456789ab"}, {"name": 3}],
    },
    {"in_flight": [{"name": "c", "key": "db:c", "change_ticket": None, "plan": "t", "run": "x"}]},
    {"slot_wait": {"priority": 7, "since": "2026-11-01T10:00:00Z"}},
    {"slot_wait": {"priority": 1, "since": "2026-11-01T10:00:00Z"}, "ticked": "t"},
    {"pending": {"by": ["b", "a", "a"], "at": "t"}, "by": ["s"], "last": {"k": 1}},
    {"pending": {"by": "x", "at": "t"}, "by": [1], "last": []},
]


@pytest.mark.req("REQ-629")
@pytest.mark.parametrize(
    ("kind", "raw"),
    [
        (kind, raw)
        for raw in _ROWS
        for kind in ("pipeline", "release")
        if kind == "release" or not raw.keys() & {"pending", "by", "last"}
    ],
)
def test_req629_record_holds_the_values_of_the_entry_today(raw, kind):
    section = "pipeline" if kind == "pipeline" else "release_pipeline"
    s = {section: {DB: {"v": 1, **raw}}}
    today = frozen.entry(s, DB, frozen.CHANGE if kind == "pipeline" else frozen.RELEASE)
    now = stored(runs(s).run(kind, DB))
    if today["state"] == "held" and now["hold"]:  # the time of a malformed hold is "now"
        today["hold"] = {**(today["hold"] or {}), "since": now["hold"]["since"]}
    assert {k: v for k, v in now.items() if k != "record_version"} == today
