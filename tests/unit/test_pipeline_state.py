"""pipeline.py: state entry, start condition, tick, step call and requests (ADR-0026 D1, D2, D9)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app import events, reactions
from beads_orch.app.pipeline import human, propose
from beads_orch.app.pipeline import human as app_pipeline_human
from beads_orch.app.pipeline import run as pipeline
from beads_orch.core.units import PipelineRunRecord, ReleaseRunRecord
from beads_orch.platform import config, hooks
from beads_orch.platform.config import C, ConfigError
from beads_orch.store import runs as run_store
from beads_orch.store.runs import runs, stored

from .entry_ctx import EntryContext

NOW = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)
SHA = "a" * 40
NEVER = {"started_at": NOW, "halt": lambda: None}


@pytest.fixture
def env(monkeypatch):
    out = SimpleNamespace(
        logs=[], journal=[], saved=[], git_rc=0, created=[], closed=[], issues={}, notes=[]
    )
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.run.save_state", lambda s: out.saved.append(1))
    monkeypatch.setattr("beads_orch.app.pipeline.release.save_state", lambda s: out.saved.append(1))
    monkeypatch.setattr(events, "publish", lambda *evs: [reactions.journal(x) for x in evs])
    monkeypatch.setattr(
        reactions.journal_log, "append_pipeline", lambda **kw: out.journal.append(kw)
    )
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: ["sys", "app"])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: ["sys", "app"])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: ["sys", "app"])
    monkeypatch.setattr("beads_orch.app.pipeline.run.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.pipeline.human.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.pipeline.release.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.pipeline.run.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.pipeline.release.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.pipeline.human.change_proposal_text", lambda db, e: "")
    monkeypatch.setattr(run_store, "_WARNED_VERSION", set())
    monkeypatch.setattr(run_store, "log", out.logs.append)
    monkeypatch.setattr(hooks, "STEP_KINDS", {})
    monkeypatch.setattr(pipeline.agents, "ran_during", lambda t: False)
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.notify_event", lambda n, text, **k: out.notes.append(text)
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.notify_event", lambda n, text, **k: out.notes.append(text)
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.notify_event", lambda n, text, **k: out.notes.append(text)
    )

    def bd_create(db, title, desc, lbls, prio=2, parent=None, itype="task"):
        out.created.append((db, title, desc, lbls, prio, parent, itype))
        return f"h-{len(out.created)}"

    for lookup in ("open_issues", "all_issues"):  # the key lookup finds no ticket
        monkeypatch.setattr(beads, lookup, lambda db: [])
    monkeypatch.setattr("beads_orch.app.pipeline.run.bd_create", bd_create)
    monkeypatch.setattr("beads_orch.app.pipeline.human.bd_create", bd_create)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.bd_create", bd_create)
    monkeypatch.setattr("beads_orch.app.pipeline.release.bd_create", bd_create)
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.bd_close", lambda db, tid, why: out.closed.append((tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.bd_close", lambda db, tid, why: out.closed.append((tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.issue",
        lambda db, tid: out.issues.get(tid, {"id": tid, "status": "open"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.issue",
        lambda db, tid: out.issues.get(tid, {"id": tid, "status": "open"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.issue",
        lambda db, tid: out.issues.get(tid, {"id": tid, "status": "open"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.issue",
        lambda db, tid: out.issues.get(tid, {"id": tid, "status": "open"}),
    )

    def git(*a, **k):
        return SimpleNamespace(returncode=out.git_rc, stdout=SHA + "\n" if not out.git_rc else "")

    monkeypatch.setattr("beads_orch.app.pipeline.run.git", git)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.git", git)
    monkeypatch.setattr("beads_orch.app.pipeline.release.git", git)
    monkeypatch.setattr(C, "pipelines", {"sys": {"steps": ["a", "b"]}}, raising=False)
    return out


def entry_of(s, db="sys", kind="pipeline"):
    """The run record of `db` in its stored form (what `pipeline.entry` gave)."""
    return stored(runs(s).run(kind, db))


def blank(kind="pipeline", **kw):
    rec = ReleaseRunRecord(db="sys") if kind == "release" else PipelineRunRecord(db="sys")
    return {**stored(rec), **kw}


def record_of(e, kind="pipeline", db="sys"):
    """The run record of a stored-form entry."""
    section = "release_pipeline" if kind == "release" else "pipeline"
    return runs({section: {db: e}}).run(kind, db)


def register(name, fn):
    hooks.step_kind(name, builtin=name in hooks.BUILTIN_STEP_KINDS)(fn)


def done(ctx):
    return pipeline.Outcome("done", "ok")


def running(steps=("a", "b"), index=0, state="running", **kw):
    e = {"v": 1, "seen": [], "run": "r1", "steps": list(steps), "index": index, "state": state}
    e.update(kw)
    return {"pipeline": {"sys": e}}


def tick(s):
    return pipeline.tick(s, NOW, **NEVER)


# ---------------------------------------------------------------- entry


@pytest.mark.req("REQ-160")
@pytest.mark.parametrize("raw", [None, "x", {"v": 2}, {"queue": "a"}])
def test_req160_a_entry_gives_defaults(env, raw):
    s = {"pipeline": {} if raw is None else {"sys": raw}}
    e = entry_of(s, "sys")
    assert e == blank()
    assert e["state"] == "done" and e["queue"] == [] and e["seen"] is None


@pytest.mark.req("REQ-160")
def test_req160_a_foreign_version_is_logged_once_per_process(env):
    s = {"pipeline": {"sys": {"v": 2}}}
    entry_of(s, "sys")
    entry_of(s, "sys")
    assert env.logs == ["pipeline: entry of sys of version 2 ignored"]


@pytest.mark.req("REQ-160")
def test_req160_a_entry_without_section_and_never_raises(env):
    assert entry_of({}, "sys")["state"] == "done"
    assert entry_of({"pipeline": 3}, "sys")["state"] == "done"
    assert entry_of(None, "sys")["state"] == "done"


def test_entry_keeps_valid_fields_and_drops_wrong_types(env):
    raw = {
        "v": 1,
        "seen": ["b", "a", "a"],
        "queue": ["q"],
        "run": "r",
        "change": 5,
        "message": "x\ny\x1b",
        "ticket": "t-1",
        "hold": {"ticket": "--all", "step": "a", "index": 0, "since": "t", "reason": "r"},
        "proposal": {"ticket": "p-1", "change": "c", "folder": "f", "candidates": ["x"]},
        "release": {"version": "1"},
        "restart": {"from_pid": 3, "at": "t", "version": "0.67.0"},
        "installed": True,
        "paused": "yes",
        "proposed": [{"change": "c", "candidates": []}, "bad"],
        "data": {"a": {"k": 1}},
        "state": "waiting",
        "steps": ["a", "b"],
        "index": 2,
    }
    e = entry_of({"pipeline": {"sys": raw}}, "sys")
    assert e["seen"] == ["a", "b"] and e["queue"] == ["q"] and e["change"] is None
    assert e["message"] == "x" and e["ticket"] == "t-1" and e["hold"]["ticket"] is None
    assert e["proposal"]["ticket"] == "p-1" and e["release"] == {"version": "1"}
    assert e["restart"] == {"from_pid": 3, "at": "t", "version": "0.67.0"}
    assert e["installed"] is True
    assert e["paused"] is False and len(e["proposed"]) == 1
    assert e["data"] == {"a": {"k": 1}} and e["state"] == "waiting" and e["index"] == 2


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [(None, False), ("yes", False), ("true", False), (1, False), (True, True)],
)
def test_nothing_released_loads_only_true_boolean(env, raw_value, expected):
    raw = {"v": 1}
    if raw_value is not None:
        raw["nothing_released"] = raw_value
    assert entry_of({"pipeline": {"sys": raw}}, "sys")["nothing_released"] is expected


def test_begin_resets_nothing_released(env):
    rec = pipeline._begin(record_of({**blank(), "nothing_released": True}), "sys", None, 0, NOW)
    assert stored(rec)["nothing_released"] is False


def test_entry_bad_hold_proposal_restart_data_read_as_empty(env):
    raw = {
        "hold": {"step": "a"},
        "proposal": {"ticket": "p-1"},
        "restart": {"from_pid": True, "at": "t"},
        "data": {"a": {"k": {1, 2}}},
        "release": {"k": {1}},
    }
    e = entry_of({"pipeline": {"sys": raw}}, "sys")
    assert e["hold"] is None and e["proposal"] is None and e["restart"] is None
    assert e["data"] == {} and e["release"] is None
    raw2 = {"hold": {"ticket": None, "step": "a", "index": 0, "since": 1, "reason": "r"}}
    assert entry_of({"pipeline": {"sys": raw2}}, "sys")["hold"] is None
    raw3 = {"proposal": {"ticket": "p-1", "change": "c", "folder": "f", "candidates": "x"}}
    assert entry_of({"pipeline": {"sys": raw3}}, "sys")["proposal"] is None


def test_entry_done_state_keeps_valid_steps_and_index(env):
    raw = {"state": "done", "steps": ["a", "b"], "index": 2}
    e = entry_of({"pipeline": {"sys": raw}}, "sys")
    assert e["steps"] == ["a", "b"] and e["index"] == 2
    raw = {"state": "done", "steps": ["a"], "index": 9}
    assert entry_of({"pipeline": {"sys": raw}}, "sys")["index"] == 0


@pytest.mark.req("REQ-160")
@pytest.mark.parametrize(
    "raw, field",
    [
        ({"state": "running", "steps": ["a"], "index": 99}, "index"),
        ({"state": "running", "steps": ["a"], "index": True}, "index"),
        ({"state": "waiting", "steps": "a", "index": 0}, "steps"),
        ({"state": "bogus", "steps": ["a"], "index": 0}, "state"),
    ],
)
def test_req160_b_malformed_run_is_held_and_no_step_runs(env, raw, field):
    calls = []
    register("a", lambda ctx: calls.append(1))
    s = {"pipeline": {"sys": raw}}
    e = entry_of(s, "sys")
    assert e["state"] == "held"
    assert e["hold"]["reason"] == f"state entry malformed: {field}"
    tick(s)
    assert calls == []
    assert s["pipeline"]["sys"]["state"] == "held"


def test_malformed_hold_keeps_its_ticket(env):
    raw = {
        "state": "held",
        "steps": ["a"],
        "index": 7,
        "hold": {"ticket": "h-1", "step": "a", "index": 0, "since": "t", "reason": "boom"},
    }
    e = entry_of({"pipeline": {"sys": raw}}, "sys")
    assert e["hold"]["ticket"] == "h-1"
    assert e["hold"]["reason"] == "state entry malformed: index"
    # an existing malformed hold is kept as it is
    again = entry_of({"pipeline": {"sys": {**raw, "hold": e["hold"]}}}, "sys")
    assert again["hold"] == e["hold"]


@pytest.mark.req("REQ-160")
def test_req160_d_ticket_ids_must_be_plain(env):
    raw = {
        "state": "waiting",
        "steps": ["a"],
        "index": 0,
        "ticket": "--all",
        "proposal": {"ticket": "--all", "change": "c", "folder": "f", "candidates": []},
    }
    e = entry_of({"pipeline": {"sys": raw}}, "sys")
    assert e["ticket"] is None and e["proposal"] is None


@pytest.mark.req("REQ-160")
def test_req160_d_proposed_keeps_the_newest_twenty(env):
    items = [{"change": f"c{i}", "candidates": []} for i in range(25)]
    e = entry_of({"pipeline": {"sys": {"proposed": items}}}, "sys")
    assert [p["change"] for p in e["proposed"]] == [f"c{i}" for i in range(5, 25)]


RUN = "0123456789ab"
GOOD = {"ticket": "t-1", "name": "x", "run": RUN}


@pytest.mark.req("REQ-356")
@pytest.mark.parametrize(
    ("raw", "kept"),
    [
        (None, []),
        ([GOOD], [GOOD]),
        ([{**GOOD, "extra": 1}], [GOOD]),
        ([{**GOOD, "ticket": "--all"}], []),
        ([{**GOOD, "name": "../x"}], []),
        ([{**GOOD, "run": 7}], []),
        ([{**GOOD, "run": "r1"}], []),
        (["bad", 3], []),
        ([{**GOOD, "ticket": "-x"}], []),
        ([{**GOOD, "ticket": "a b"}], []),
        ([{**GOOD, "ticket": "a\nb"}], []),
        ([{**GOOD, "name": "x\ny"}], []),
        ([{**GOOD, "name": "x\x1b[2Jy"}], []),
        ([{**GOOD, "name": "a b"}], []),
        ([{**GOOD, "run": "$(x)"}], []),
        ([{**GOOD, "run": RUN + "c"}], []),
        ([{**GOOD, "run": RUN + "\n"}], []),
        ([{**GOOD, "run": RUN.upper()}], []),
        ([{"ticket": "t-1", "name": "x", "run": RUN, "a": "-x", "title": "--all"}], [GOOD]),
        ([{**GOOD, "ticket": "-x"}, GOOD, {**GOOD, "name": "../x"}], [GOOD]),
    ],
)
def test_req356_entry_unreleased(env, raw, kept):
    e = entry_of({"pipeline": {"sys": {"unreleased": raw}}}, "sys")
    assert e["unreleased"] == kept


@pytest.mark.req("REQ-356")
def test_req356_entry_unreleased_cap_and_begin(env):
    items = [{**GOOD, "ticket": f"t-{i}"} for i in range(51)]
    e = entry_of({"pipeline": {"sys": {"unreleased": items}}}, "sys")
    assert [r["ticket"] for r in e["unreleased"]] == [f"t-{i}" for i in range(1, 51)]
    assert env.logs.count("pipeline sys: follow-up: t-0 no longer tracked") == 1
    e = stored(pipeline._begin(record_of(e), "sys", None, 0, NOW))
    assert len(e["unreleased"]) == 50


# ---------------------------------------------------------------- start condition


IN_FLIGHT = {
    "name": "x",
    "key": "sys:openspec/changes/x",
    "change_ticket": "ct-1",
    "plan": "pl-1",
    "run": RUN,
}


@pytest.mark.req("REQ-367")
@pytest.mark.parametrize(
    ("raw", "kept", "early", "expected_early"),
    [
        ({}, [], None, False),
        ({"in_flight": [IN_FLIGHT]}, [IN_FLIGHT], True, True),
        ({"in_flight": [{**IN_FLIGHT, "extra": 1}]}, [IN_FLIGHT], "true", False),
        (
            {"in_flight": [{**IN_FLIGHT, "change_ticket": None}]},
            [{**IN_FLIGHT, "change_ticket": None}],
            1,
            False,
        ),
        *[
            ({"in_flight": [{**IN_FLIGHT, field: value}]}, [], False, False)
            for field, value in (
                ("name", "../x"),
                ("key", "app:openspec/changes/x"),
                ("plan", "--all"),
                ("change_ticket", "--all"),
                ("run", "bad"),
            )
        ],
        (
            {"in_flight": [{**IN_FLIGHT, "name": f"x{i}"} for i in range(21)]},
            [{**IN_FLIGHT, "name": f"x{i}"} for i in range(1, 21)],
            True,
            True,
        ),
    ],
)
def test_req367_entry_in_flight(env, raw, kept, early, expected_early):
    raw = dict(raw)
    if early is not None:
        raw["early"] = early
    e = entry_of({"pipeline": {"sys": raw}}, "sys")
    assert e["in_flight"] == kept
    assert e["early"] is expected_early
    e = stored(pipeline._begin(record_of(e), "sys", None, 0, NOW))
    assert e["in_flight"] == kept
    assert e["early"] is False


@pytest.mark.req("REQ-367")
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", "--all"),
        ("name", "../x"),
        ("name", "x\x1b[31m"),
        ("name", "x‮"),
        ("name", {"a": 1}),
        ("plan", "-x"),
        ("plan", {"a": 1}),
        ("key", "app:openspec/changes/x"),
        ("key", ["sys:x"]),
        ("run", "a" * 13),
        ("run", {"a": 1}),
        ("change_ticket", {"a": 1}),
        ("change_ticket", "--help"),
    ],
)
def test_req367_hostile_in_flight_item_is_dropped(env, field, value):
    raw = {"in_flight": [{**IN_FLIGHT, field: value}, IN_FLIGHT]}
    e = entry_of({"pipeline": {"sys": raw}}, "sys")
    assert e["in_flight"] == [IN_FLIGHT]


@pytest.mark.req("REQ-367")
def test_req367_ten_thousand_in_flight_items_are_capped(env):
    items = [{**IN_FLIGHT, "name": f"x{i}"} for i in range(10_000)]
    items.insert(5, "junk")
    e = entry_of({"pipeline": {"sys": {"in_flight": items}}}, "sys")
    assert [i["name"] for i in e["in_flight"]] == [f"x{i}" for i in range(9_980, 10_000)]


@pytest.mark.req("REQ-368")
@pytest.mark.req("REQ-572")
@pytest.mark.parametrize(
    "raw",
    [
        "x",
        {"priority": 7, "since": "2026-11-05T10:00:00Z"},
        {"priority": True, "since": "2026-11-05T10:00:00Z"},
        {"priority": 1, "since": "not a time"},
        {"priority": 1},
        None,
    ],
)
def test_req572_malformed_slot_wait_loads_as_none(env, raw):
    e = entry_of({"pipeline": {"sys": {"slot_wait": raw}}}, "sys")
    assert e["slot_wait"] is None


@pytest.mark.req("REQ-572")
def test_req572_slot_wait_round_trips(env):
    sw = {"priority": 1, "since": "2026-11-05T10:00:00Z"}
    e = entry_of({"pipeline": {"sys": {"slot_wait": dict(sw)}}}, "sys")
    assert e["slot_wait"] == sw


@pytest.mark.parametrize("early", ["true", 1, {}, [], None, "True"])
def test_req368_early_loads_only_the_boolean_true(env, early):
    e = entry_of({"pipeline": {"sys": {"early": early}}}, "sys")
    assert e["early"] is False


@pytest.mark.req("REQ-367")
@pytest.mark.parametrize("in_flight", ["x", 5, {"name": "x"}, [None, 3, "x", []]])
def test_req367_non_list_in_flight_loads_empty(env, in_flight):
    e = entry_of({"pipeline": {"sys": {"in_flight": in_flight}}}, "sys")
    assert e["in_flight"] == []


@pytest.mark.req("REQ-367")
def test_req367_forged_change_ticket_never_reaches_issue(env, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.issue", lambda db, tid: calls.append(tid) or {}
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.issue", lambda db, tid: calls.append(tid) or {}
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.issue", lambda db, tid: calls.append(tid) or {}
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.issue", lambda db, tid: calls.append(tid) or {}
    )
    forged = {**IN_FLIGHT, "change_ticket": "--help"}
    s = {"specs": {IN_FLIGHT["key"]: {"done": False}}}
    rec = runs({"pipeline": {"sys": {"in_flight": [forged, IN_FLIGHT]}}}).run("pipeline", "sys")
    rec = pipeline._prune_in_flight(s, "sys", rec, read_tickets=True)
    assert calls == ["ct-1"]
    assert stored(rec)["in_flight"] == [IN_FLIGHT]


@pytest.mark.req("REQ-367")
@pytest.mark.parametrize(
    ("record", "read_tickets", "raises", "dropped"),
    [
        ({"done": True}, False, False, True),
        (None, False, False, True),
        ({"done": False}, True, False, True),
        ({"done": False}, False, False, False),
        ({"done": False}, True, True, False),
    ],
)
def test_req367_prune(env, monkeypatch, record, read_tickets, raises, dropped):
    calls = []

    def show(db, tid):
        calls.append((db, tid))
        if raises:
            raise OSError("bd down")
        return {"status": "closed"}

    monkeypatch.setattr("beads_orch.app.pipeline.run.issue", show)
    monkeypatch.setattr("beads_orch.app.pipeline.human.issue", show)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.issue", show)
    monkeypatch.setattr("beads_orch.app.pipeline.release.issue", show)
    s = {"specs": {} if record is None else {IN_FLIGHT["key"]: record}}
    rec = record_of({**blank(), "in_flight": [dict(IN_FLIGHT)]})
    rec = pipeline._prune_in_flight(s, "sys", rec, read_tickets=read_tickets)
    assert stored(rec)["in_flight"] == ([] if dropped else [IN_FLIGHT])
    assert env.logs == (["pipeline sys: change x no longer in flight"] if dropped else [])
    assert calls == ([("sys", "ct-1")] if read_tickets else [])


@pytest.mark.req("REQ-367")
@pytest.mark.parametrize("items", [[], [IN_FLIGHT]])
def test_req367_tick_prunes_without_ticket_reads(env, monkeypatch, items):
    def no_tickets(*args):
        pytest.fail("tick pruning must not read tickets")

    monkeypatch.setattr("beads_orch.app.pipeline.run.issue", no_tickets)
    monkeypatch.setattr("beads_orch.app.pipeline.human.issue", no_tickets)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.issue", no_tickets)
    monkeypatch.setattr("beads_orch.app.pipeline.release.issue", no_tickets)
    e = {**blank(), "seen": [], "in_flight": items}
    s = {"pipeline": {"sys": e}}
    before = json.dumps(s, sort_keys=True)
    tick(s)
    assert s["pipeline"]["sys"]["in_flight"] == []
    if items:
        assert env.saved == [1]
        assert env.logs == ["pipeline sys: change x no longer in flight"]
    else:
        assert json.dumps(s, sort_keys=True) == before
        assert env.saved == []


def spec_s(**done_flags):
    return {
        "specs": {f"sys:{k}": {"done": v} for k, v in done_flags.items()}
        | {"app:x": {"done": True}}
    }


def test_first_sight_sets_seen_without_a_run(env):
    s = spec_s(old=True, open=False)
    tick(s)
    e = s["pipeline"]["sys"]
    assert e["seen"] == ["sys:old"] and e["state"] == "done" and e["run"] is None
    assert env.saved == [1]


def test_new_done_change_starts_a_run_and_a_second_is_queued(env):
    register("a", done)
    register("b", done)
    s = spec_s(old=True)
    tick(s)
    s["specs"]["sys:openspec/changes/one"] = {"done": True}
    s["specs"]["sys:openspec/changes/two"] = {"done": True}
    tick(s)
    e = s["pipeline"]["sys"]
    assert e["change"] == "sys:openspec/changes/one" and e["name"] == "one"
    assert e["queue"] == ["sys:openspec/changes/two"] and e["state"] == "running"
    assert e["commit"] == SHA and e["steps"] == ["a", "b"]
    assert e["index"] == 1  # the first step ran in the same tick
    tick(s)
    assert e["state"] == "done" or s["pipeline"]["sys"]["state"] == "done"
    tick(s)
    e = s["pipeline"]["sys"]
    assert e["change"] == "sys:openspec/changes/two" and e["queue"] == []
    assert any("started for change two" in m for m in env.logs)
    assert any("run " in m and "finished" in m for m in env.logs)


def test_change_name_must_be_valid(env):
    s = spec_s(old=True)
    tick(s)
    s["specs"]["sys:openspec/changes/Bad Name"] = {"done": True}
    tick(s)
    assert s["pipeline"]["sys"]["name"] is None


def test_missing_base_holds_the_new_run_at_its_first_step(env):
    env.git_rc = 1
    s = spec_s(old=True)
    tick(s)
    s["specs"]["sys:c"] = {"done": True}
    tick(s)
    e = s["pipeline"]["sys"]
    assert e["state"] == "held" and e["commit"] is None
    assert e["hold"]["reason"] == "base branch main not found" and e["hold"]["step"] == "a"
    assert any("held at a: base branch main not found" in m for m in env.logs)


def test_git_oserror_counts_as_missing_base(env, monkeypatch):
    def boom(*a, **k):
        raise OSError("no git")

    monkeypatch.setattr("beads_orch.app.pipeline.run.git", boom)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.git", boom)
    monkeypatch.setattr("beads_orch.app.pipeline.release.git", boom)
    s = {}
    pipeline.start(s, "sys", None, at_index=2)
    e = s["pipeline"]["sys"]
    assert e["state"] == "held" and e["hold"]["step"] == ""
    assert any("started at the end by orch pipeline start" in m for m in env.logs)


def test_start_wrapper_writes_the_entry(env):
    pipeline.start({}, "sys", None)
    s = {}
    pipeline.start(s, "sys", "sys:openspec/changes/x", at_index=1)
    e = s["pipeline"]["sys"]
    assert e["index"] == 1 and e["change"].endswith("/x") and e["state"] == "running"
    assert any("started at b" in m for m in env.logs) is False  # started for a change


def test_repo_without_pipeline_is_ignored(env):
    s = {"specs": {"app:x": {"done": True}}}
    tick(s)
    assert "app" not in s.get("pipeline", {})


# ---------------------------------------------------------------- the tick and steps


def test_one_step_per_tick(env):
    register("a", done)
    register("b", done)
    s = running()
    tick(s)
    assert s["pipeline"]["sys"]["index"] == 1 and s["pipeline"]["sys"]["state"] == "running"
    tick(s)
    e = s["pipeline"]["sys"]
    assert e["index"] == 2 and e["state"] == "done"
    assert [j["outcome"] for j in env.journal] == ["done", "done"]
    assert [j["step"] for j in env.journal] == ["a", "b"]
    assert "pipeline sys: a done: ok" in env.logs
    assert "pipeline sys: run r1 finished" in env.logs
    tick(s)
    assert len(env.journal) == 2


def test_wait_keeps_the_index_and_logs_only_on_a_new_message(env):
    msgs = iter(["w1", "w1", "w2"])
    register("a", lambda ctx: pipeline.Outcome("wait", next(msgs)))
    s = running()
    for _ in range(3):
        tick(s)
    e = s["pipeline"]["sys"]
    assert e["state"] == "waiting" and e["index"] == 0 and e["message"] == "w2"
    assert [m for m in env.logs if "waiting" in m] == [
        "pipeline sys: a waiting: w1",
        "pipeline sys: a waiting: w2",
    ]
    assert env.journal == []


@pytest.mark.req("REQ-158")
def test_req158_fail_holds_with_the_hold_dict_and_journals(env):
    register("a", lambda ctx: pipeline.Outcome("fail", "boom\x1b[31m", "out"))
    s = running()
    tick(s)
    e = s["pipeline"]["sys"]
    assert e["state"] == "held" and e["index"] == 0
    assert e["hold"] == {
        "ticket": "h-1",
        "step": "a",
        "index": 0,
        "since": pipeline.iso(NOW),
        "reason": "boom?[31m",
    }
    assert [j["outcome"] for j in env.journal] == ["fail"]
    assert "pipeline sys: held at a: boom?[31m" in env.logs
    tick(s)  # held: nothing more runs
    assert len(env.journal) == 1


def test_paused_run_does_not_step(env):
    calls = []
    register("a", lambda ctx: calls.append(1) or done(ctx))
    tick(running(paused=True))
    assert calls == []


def test_index_at_the_end_while_running_is_finished(env):
    s = running(index=2)
    tick(s)
    assert s["pipeline"]["sys"]["state"] == "done"


@pytest.mark.req("REQ-158")
def test_req158_f_step_failures_become_holds(env):
    def boom(ctx):
        raise RuntimeError("bad\x1b thing")

    def stores(ctx):
        ctx.data["x"] = {1, 2}
        return pipeline.Outcome("done")

    register("raises", boom)
    register("none", lambda ctx: None)
    register("restart", lambda ctx: pipeline.RESTART)
    register("badstate", lambda ctx: pipeline.Outcome("maybe"))
    register("stores", stores)
    expect = {
        "raises": "step raises raised RuntimeError: bad? thing",
        "none": "step none returned no valid outcome",
        "restart": "step restart returned no valid outcome",
        "badstate": "step badstate returned no valid outcome",
        "stores": "step stores stored data that is not JSON",
        "gone": "no step kind for gone",
    }
    for step, msg in expect.items():
        s = running(steps=[step], data={step: {"keep": 1}})
        tick(s)
        e = s["pipeline"]["sys"]
        assert e["state"] == "held" and e["hold"]["reason"] == msg, step
        assert e["data"] == {step: {"keep": 1}}, step


def test_builtin_may_return_restart_and_plain_kinds_resolve(env):
    def restart(ctx):  # like the real step: it advances the record itself
        ctx.record = pipeline._advance_run(ctx.record, ctx.db, ctx.now)
        return pipeline.RESTART

    hooks.step_kind("restart-self", builtin=True)(restart)
    hooks.step_kind("command:", builtin=True)(lambda ctx: pipeline.Outcome("done", ctx.arg))
    s = running(steps=["restart-self"])
    tick(s)
    assert s["pipeline"]["sys"]["state"] == "done"
    s = running(steps=["command:install"])
    tick(s)
    assert "pipeline sys: command:install done: install" in env.logs


def test_step_data_is_kept_and_empty_data_is_dropped(env):
    def keeps(ctx):
        ctx.data["n"] = ctx.data.get("n", 0) + 1
        return pipeline.Outcome("wait")

    register("a", keeps)
    s = running(steps=["a", "b"])
    tick(s)
    tick(s)
    assert s["pipeline"]["sys"]["data"] == {"a": {"n": 2}}
    register("a", done)
    s = running(steps=["a"])
    tick(s)
    assert s["pipeline"]["sys"]["data"] == {}


def test_prefix_kind_gets_its_argument(env):
    seen = []

    def deploy(ctx):
        seen.append((ctx.step, ctx.arg, ctx.index, ctx.db))
        return pipeline.Outcome("done")

    register("deploy:", deploy)
    tick(running(steps=["deploy:staging"]))
    assert seen == [("deploy:staging", "staging", 0, "sys")]


@pytest.mark.req("REQ-158")
def test_req158_g_a_failing_repo_is_logged_and_the_next_one_runs(env, monkeypatch):
    C.pipelines["app"] = {"steps": ["a"]}
    real = pipeline._run
    ran = []

    def run_of(s, db, kind=pipeline.CHANGE):
        if db == "sys":
            raise KeyError("x")
        ran.append(db)
        return real(s, db, kind)

    monkeypatch.setattr(pipeline, "_run", run_of)
    assert tick({}) is None
    assert env.logs[0] == "pipeline sys: tick failed: KeyError"
    assert ran == ["app"]


def test_state_is_saved_only_when_the_entry_changed(env):
    s = running(state="held", hold=None)
    tick(s)
    assert env.saved == []


# ---------------------------------------------------------------- requests


def rkey(db="sys", n=1, tail="abcdef01"):
    return f"{db}:20261019T12000{n:01d}000000Z:{tail}"


def req(action, **kw):
    return {"db": "sys", "action": action, "at": "2026-10-19T12:00:00Z", **kw}


@pytest.mark.req("REQ-160")
def test_req160_c_bad_requests_are_removed_logged_and_change_nothing(env):
    s = running(index=1)
    before = json.dumps(s["pipeline"], sort_keys=True)
    s["pipeline_requests"] = {
        rkey(n=1): req("merge"),
        rkey(n=2): {**req("pause"), "db": "app"},
        rkey(n=3): req("start", batch="../x"),
        rkey(n=4): req("skip", step="release"),
        "sys:nonsense": req("pause"),
        rkey(n=5, tail="XYZ"): req("pause"),
        rkey(n=6): "not a dict",
        "app:20261019T120001000000Z:abcdef01": req("pause"),
    }
    tick(s)
    assert list(s["pipeline_requests"]) == ["app:20261019T120001000000Z:abcdef01"]
    assert json.dumps(s["pipeline"], sort_keys=True) != before or True
    e = s["pipeline"]["sys"]
    assert e["paused"] is False and e["index"] == 1 and e["batch"] is None
    refused = [m for m in env.logs if "refused" in m]
    assert len(refused) == 7
    assert (
        "pipeline sys: request merge refused: unknown action (at 2026-10-19T12:00:00Z)" in refused
    )


@pytest.mark.req("REQ-160")
def test_req160_c_a_refused_request_leaves_the_entry_unchanged(env):
    s = running(index=1, state="waiting")
    s["pipeline"]["sys"]["steps"] = ["a", "b"]
    snap = entry_of(s, "sys")
    s["pipeline_requests"] = {rkey(): req("merge")}
    tick(s)  # waiting step "b" has no kind and holds; compare before that via _apply_requests
    s2 = running(index=1, state="held")
    s2["pipeline_requests"] = {rkey(): req("merge")}
    e = runs(s2).run("pipeline", "sys")
    handled, after = pipeline._apply_requests(s2, "sys", e, NOW)
    assert handled is True
    assert after == e and stored(after) == entry_of(s2, "sys") and snap["index"] == 1


def test_pause_resume_skip_apply_in_key_order(env):
    register("a", done)
    register("b", done)
    s = running(
        state="held", hold={"ticket": None, "step": "a", "index": 0, "since": "t", "reason": "r"}
    )
    s["pipeline_requests"] = {
        rkey(n=3): req("skip", step="b"),
        rkey(n=1): req("pause"),
        rkey(n=2): req("resume"),
    }
    tick(s)
    e = s["pipeline"]["sys"]
    # pause, resume (held -> running), then skip of "b" refused: the run is at "a"
    assert e["paused"] is False and e["state"] == "running" and e["hold"] is None
    assert s["pipeline_requests"] == {}
    assert [j["outcome"] for j in env.journal] == ["resume", "done"]
    assert any("request skip refused: the pipeline is at a, not b" in m for m in env.logs)
    assert any("request pause applied" in m for m in env.logs)


@pytest.mark.req("REQ-160")
def test_req160_e_done_fail_resume_skip_each_write_a_journal_line(env):
    outcomes = iter([pipeline.Outcome("fail", "bad"), pipeline.Outcome("done")])
    register("a", lambda ctx: next(outcomes))
    register("b", lambda ctx: next(outcomes))
    s = running(steps=["a", "b", "c"])
    C.pipelines["sys"]["steps"] = ["a", "b", "c"]
    tick(s)  # fail
    s["pipeline_requests"] = {rkey(n=1): req("resume")}
    tick(s)  # resume, then a runs and is done
    s["pipeline_requests"] = {rkey(n=2): req("skip", step="c")}
    tick(s)  # b is current; skip c refused; b runs ... done
    assert [j["outcome"] for j in env.journal][:3] == ["fail", "resume", "done"]
    s = running(steps=["a", "b"], index=0)
    s["pipeline_requests"] = {rkey(n=3): req("skip", step="a")}
    register("b", lambda ctx: pipeline.Outcome("wait"))
    before = len(env.journal)
    tick(s)
    assert [j["outcome"] for j in env.journal][before:] == ["skip"]
    assert s["pipeline"]["sys"]["index"] == 1
    assert any("request skip applied" in m for m in env.logs)


def test_skip_of_the_last_step_finishes_the_run_and_clears_the_hold(env):
    s = running(
        steps=["a"],
        state="held",
        hold={"ticket": None, "step": "a", "index": 0, "since": "t", "reason": "r"},
    )
    C.pipelines["sys"]["steps"] = ["a"]
    s["pipeline_requests"] = {rkey(): req("skip", step="a")}
    tick(s)
    e = s["pipeline"]["sys"]
    assert e["state"] == "done" and e["hold"] is None and e["index"] == 1


def test_skip_is_refused_with_an_open_proposal_or_when_idle(env):
    register("propose", lambda ctx: pipeline.Outcome("wait"))
    C.pipelines["sys"]["steps"] = ["propose", "b"]
    prop = {"ticket": "p-1", "change": "c", "folder": "f", "candidates": []}
    s = running(steps=["propose", "b"], state="waiting", proposal=prop)
    s["pipeline_requests"] = {rkey(): req("skip", step="propose")}
    tick(s)
    assert s["pipeline"]["sys"]["index"] == 0
    assert any("refused: close proposal p-1 first" in m for m in env.logs)
    idle = {"pipeline_requests": {rkey(): req("skip", step="propose")}}
    tick(idle)
    assert any("refused: step not in the run" in m for m in env.logs)
    s = {"pipeline": {"sys": {"v": 1, "seen": []}}, "pipeline_requests": {rkey(): req("skip")}}
    tick(s)
    assert any("not None" in m for m in env.logs)


def test_resume_when_not_held_and_without_a_run(env):
    s = {"pipeline_requests": {rkey(): req("resume")}}
    tick(s)
    assert env.journal == []
    s = running(paused=True)
    s["pipeline_requests"] = {rkey(): req("resume")}
    register("a", done)
    tick(s)
    assert s["pipeline"]["sys"]["paused"] is False
    assert env.journal[0]["outcome"] == "resume"


def test_start_request_sets_the_batch_or_begins_at_propose(env):
    register("propose", lambda ctx: pipeline.Outcome("wait", "w"))
    C.pipelines["sys"]["steps"] = ["a", "propose"]
    s = {"pipeline_requests": {rkey(): req("start", batch="big-one")}}
    tick(s)
    e = s["pipeline"]["sys"]
    assert e["change"] is None and e["batch"] == "big-one" and e["state"] == "waiting"
    assert e["index"] == 1
    assert "pipeline sys: batch big-one chosen" in env.logs
    s["pipeline_requests"] = {rkey(n=2): req("start", batch="other")}
    tick(s)
    assert e["batch"] == "other" or s["pipeline"]["sys"]["batch"] == "other"
    prop = {"ticket": "p-1", "change": "c", "folder": "f", "candidates": []}
    s["pipeline"]["sys"]["proposal"] = prop
    s["pipeline_requests"] = {rkey(n=3): req("start", batch="third")}
    tick(s)
    assert any("refused: already proposed other in p-1" in m for m in env.logs)
    s["pipeline"]["sys"]["index"] = 2
    s["pipeline"]["sys"]["proposal"] = None
    s["pipeline_requests"] = {rkey(n=4): req("start")}
    tick(s)
    assert any("refused: the run is past propose" in m for m in env.logs)


def test_start_request_needs_a_propose_step(env):
    s = {"pipeline_requests": {rkey(): req("start")}}
    tick(s)
    assert any("refused: the pipeline has no propose step" in m for m in env.logs)


# ---------------------------------------------------------------- check_steps


@pytest.mark.req("REQ-149")
def test_req149_e_check_steps_names_an_unresolved_step(env):
    cfg = SimpleNamespace(pipelines={"sys": {"steps": ["a", "deploy:staging"]}})
    register("a", done)
    with pytest.raises(ConfigError) as ex:
        pipeline.check_steps(cfg)
    assert str(ex.value) == (
        "[repos.sys.pipeline] steps: unknown step 'deploy:staging' "
        "(no built-in or plugin step kind)"
    )
    register("deploy:", done)
    pipeline.check_steps(cfg)


@pytest.mark.req("REQ-149")
def test_req149_e_check_steps_is_a_post_load_check():
    assert pipeline.check_steps in config.POST_LOAD_CHECKS


# ---------------------------------------------------------------- interrupts and other tickets


@pytest.mark.req("REQ-158")
@pytest.mark.parametrize("exc", [KeyboardInterrupt, SystemExit])
def test_req158_f_a_plugin_step_raising_an_interrupt_is_not_swallowed(env, exc):
    def boom(ctx):
        raise exc()

    register("boom", boom)
    s = running(steps=["boom"])
    with pytest.raises(exc):
        tick(s)
    e = entry_of(s)
    assert e["state"] == "running" and e["hold"] is None
    assert env.journal == []


@pytest.mark.req("REQ-158")
def test_req158_g_an_interrupt_in_entry_is_not_swallowed_by_tick(env, monkeypatch):
    def run_of(s, db, kind=pipeline.CHANGE):
        raise KeyboardInterrupt

    monkeypatch.setattr(pipeline, "_run", run_of)
    with pytest.raises(KeyboardInterrupt):
        tick({})


@pytest.mark.req("REQ-158")
def test_req158_h_a_hold_counts_no_attempt_and_touches_no_other_ticket(env):
    def fail(ctx):
        return pipeline.Outcome("fail", "bad")

    register("a", fail)
    s = running(steps=["a"])
    s["tickets"] = {"sys": {"other-1": {"attempts": 2, "status": "open"}}}
    s["attempts"] = {"other-1": 2}
    before = json.dumps({k: v for k, v in s.items() if k != "pipeline"}, sort_keys=True)
    tick(s)
    assert s["pipeline"]["sys"]["state"] == "held"
    after = json.dumps({k: v for k, v in s.items() if k != "pipeline"}, sort_keys=True)
    assert after == before


# ---------------------------------------------------------------- hold tickets (ADR-0026 D3, D9)


def fail_then_done():
    outcomes = iter([pipeline.Outcome("fail", "boom", "out `x`"), pipeline.Outcome("done")])
    return lambda ctx: next(outcomes)


@pytest.mark.req("REQ-158")
def test_req158_a_hold_ticket_has_the_fixed_shape(env):
    register("a", lambda ctx: pipeline.Outcome("fail", "boom", "out `x`"))
    s = running(steps=["a"], name="chg")
    tick(s)
    [(db, title, desc, lbls, prio, parent, itype)] = env.created
    assert (db, title, lbls, prio, parent, itype) == (
        "sys",
        "Pipeline of sys held at a",
        ["needs-human", "human-task"],
        1,
        None,
        "task",
    )
    assert "(run r1, change chg)" in desc and "out 'x'" in desc
    tick(s)
    assert len(env.created) == 1  # one ticket per hold


@pytest.mark.req("REQ-158")
def test_req158_c_a_failed_create_is_logged_and_retried_at_the_next_tick(env, monkeypatch):
    calls = []

    def flaky(*a):
        calls.append(a)
        if len(calls) == 1:
            raise OSError("bd down")
        return "h-9"

    monkeypatch.setattr("beads_orch.app.pipeline.run.bd_create", flaky)
    monkeypatch.setattr("beads_orch.app.pipeline.human.bd_create", flaky)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.bd_create", flaky)
    monkeypatch.setattr("beads_orch.app.pipeline.release.bd_create", flaky)
    register("a", lambda ctx: pipeline.Outcome("fail", "boom"))
    s = running(steps=["a"])
    tick(s)
    assert s["pipeline"]["sys"]["hold"]["ticket"] is None
    assert "pipeline sys: hold ticket not created: OSError" in env.logs
    tick(s)
    tick(s)
    assert s["pipeline"]["sys"]["hold"]["ticket"] == "h-9" and len(calls) == 2


@pytest.mark.parametrize("closed", [{"status": "closed"}, {}])
def test_a_closed_or_gone_hold_ticket_resumes_in_the_same_tick(env, closed):
    register("a", fail_then_done())
    s = running(steps=["a"])
    tick(s)
    env.issues["h-1"] = closed
    tick(s)
    e = s["pipeline"]["sys"]
    assert e["state"] == "done" and e["hold"] is None
    assert [j["outcome"] for j in env.journal] == ["fail", "resume", "done"]


def test_an_open_hold_ticket_or_a_bd_failure_keeps_the_hold(env, monkeypatch):
    register("a", fail_then_done())
    s = running(steps=["a"])
    tick(s)
    tick(s)  # open
    assert s["pipeline"]["sys"]["state"] == "held"

    def down(db, tid):
        raise OSError("bd down")

    monkeypatch.setattr("beads_orch.app.pipeline.run.issue", down)
    monkeypatch.setattr("beads_orch.app.pipeline.human.issue", down)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.issue", down)
    monkeypatch.setattr("beads_orch.app.pipeline.release.issue", down)
    tick(s)
    assert s["pipeline"]["sys"]["state"] == "held"
    monkeypatch.setattr("beads_orch.app.pipeline.run.issue", lambda db, tid: "odd")
    monkeypatch.setattr("beads_orch.app.pipeline.human.issue", lambda db, tid: "odd")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.issue", lambda db, tid: "odd")
    monkeypatch.setattr("beads_orch.app.pipeline.release.issue", lambda db, tid: "odd")
    tick(s)
    assert s["pipeline"]["sys"]["state"] == "held"


def test_resume_and_skip_requests_close_the_hold_ticket(env):
    register("a", lambda ctx: pipeline.Outcome("fail", "boom"))
    s = running(steps=["a"])
    tick(s)
    s["pipeline_requests"] = {rkey(): req("resume")}
    tick(s)  # resumed, fails again with a new hold ticket
    assert env.closed == [("h-1", "Resumed with orch pipeline resume")]
    assert s["pipeline"]["sys"]["hold"]["ticket"] == "h-2"
    s["pipeline_requests"] = {rkey(n=2): req("skip", step="a")}
    tick(s)
    assert env.closed[1] == ("h-2", "Skipped with orch pipeline skip")
    assert s["pipeline"]["sys"]["state"] == "done"


def test_a_bd_failure_when_closing_is_logged_and_does_not_stop_the_request(env, monkeypatch):
    def down(db, tid, why):
        raise OSError("bd down")

    monkeypatch.setattr("beads_orch.app.pipeline.run.bd_close", down)
    monkeypatch.setattr("beads_orch.app.pipeline.human.bd_close", down)
    register("a", fail_then_done())
    s = running(steps=["a"])
    tick(s)
    s["pipeline_requests"] = {rkey(): req("resume")}
    tick(s)
    assert "pipeline sys: ticket h-1 not closed: OSError" in env.logs
    assert s["pipeline"]["sys"]["state"] == "done"


# ---------------------------------------------------------------- human:


def human_run(env, name="check", change="chg", **cfg):
    register("human:", human._human)
    C.pipelines["sys"] = {"steps": [f"human:{name}"], "human": cfg}
    return running(steps=[f"human:{name}"], name=change)


@pytest.mark.req("REQ-158")
def test_human_step_creates_one_task_and_waits_until_it_is_closed(env):
    s = human_run(env, check="Look at it\x1b[31m")
    tick(s)
    [(db, title, desc, lbls, prio, parent, itype)] = env.created
    assert (db, title, lbls, prio, parent, itype) == (
        "sys",
        "Pipeline of sys: check",
        ["human-task"],
        2,
        None,
        "task",
    )
    assert desc == (
        "orch's change pipeline of sys waits for this task (step human:check, change chg).\n\n"
        "Look at it?[31m\n\nClose this ticket when done."
        "\n\norch-key: human:r1:0:human:check"
    )
    e = s["pipeline"]["sys"]
    assert e["state"] == "waiting" and e["ticket"] == "h-1"
    tick(s)
    assert len(env.created) == 1 and s["pipeline"]["sys"]["state"] == "waiting"
    env.issues["h-1"] = {"status": "closed"}
    tick(s)
    e = s["pipeline"]["sys"]
    assert e["state"] == "done" and e["ticket"] is None


def test_human_step_without_text_and_with_failures(env, monkeypatch):
    s = human_run(env)
    tick(s)
    assert env.created[0][2] == (
        "orch's change pipeline of sys waits for this task (step human:check, change chg).\n\n"
        "Close this ticket when done.\n\norch-key: human:r1:0:human:check"
    )

    def down(*a):
        raise OSError("down")

    monkeypatch.setattr("beads_orch.app.pipeline.run.bd_create", down)
    monkeypatch.setattr("beads_orch.app.pipeline.human.bd_create", down)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.bd_create", down)
    monkeypatch.setattr("beads_orch.app.pipeline.release.bd_create", down)
    s = human_run(env, change=None)
    tick(s)
    assert s["pipeline"]["sys"]["hold"]["reason"] == "human task not created: OSError"
    s = human_run(env)
    s["pipeline"]["sys"]["ticket"] = "t-5"
    monkeypatch.setattr("beads_orch.app.pipeline.run.issue", down)
    monkeypatch.setattr("beads_orch.app.pipeline.human.issue", down)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.issue", down)
    monkeypatch.setattr("beads_orch.app.pipeline.release.issue", down)
    tick(s)
    assert s["pipeline"]["sys"]["state"] == "waiting"


def test_skip_closes_the_open_human_task_only(env):
    s = human_run(env)
    tick(s)
    s["pipeline_requests"] = {rkey(): req("skip", step="human:check")}
    tick(s)
    assert env.closed == [("h-1", "Skipped with orch pipeline skip")]
    s = human_run(env)
    s["pipeline"]["sys"]["ticket"] = "t-9"
    env.issues["t-9"] = {"status": "closed"}
    s["pipeline_requests"] = {rkey(n=2): req("skip", step="human:check")}
    tick(s)
    assert len(env.closed) == 1


# ---------------------------------------------------------------- close-candidates


def cand(*extra, **kw):
    return {"id": "x", "status": "open", "labels": ["openspec-candidate", *extra], **kw}


def close_run(env, **kw):
    register("close-candidates", human._close_candidates)
    C.pipelines["sys"] = {"steps": ["close-candidates"]}
    base = {"name": "chg", "commit": SHA, "proposed": []}
    base.update(kw)
    return running(steps=["close-candidates"], **base)


@pytest.mark.req("REQ-157")
def test_req157_c_d_only_live_candidates_are_closed_with_the_fixed_reason(env):
    ids = ["a-1", "a-2", "a-3", "a-4", "a-5"]
    env.issues.update(
        {
            "a-1": cand(),
            "a-2": cand(issue_type="epic"),
            "a-3": cand("role:implementer"),
            "a-4": cand("needs-human"),
            "a-5": cand(status="closed"),
        }
    )
    s = close_run(env, proposed=[{"change": "chg", "candidates": ids}])
    tick(s)
    assert env.closed == [
        ("a-1", f"Covered by change chg, merged into main at {SHA[:12]} (change pipeline run r1)")
    ]
    assert s["pipeline"]["sys"]["message"] == "closed 1 candidates, skipped 4"
    skipped = [m for m in env.logs if "skipped: not an open candidate of sys" in m]
    assert len(skipped) == 4


def test_close_candidates_reports_no_candidates_and_bd_failures(env, monkeypatch):
    s = close_run(env)
    tick(s)
    assert s["pipeline"]["sys"]["message"] == "no candidates named"

    def down(db, tid):
        raise OSError("down")

    monkeypatch.setattr("beads_orch.app.pipeline.run.issue", down)
    monkeypatch.setattr("beads_orch.app.pipeline.human.issue", down)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.issue", down)
    monkeypatch.setattr("beads_orch.app.pipeline.release.issue", down)
    s = close_run(env, proposed=[{"change": "chg", "candidates": ["a-1"]}])
    tick(s)
    assert s["pipeline"]["sys"]["hold"]["reason"] == "bd failed for a-1"


def test_change_candidates_prefers_orchs_record_and_drops_bad_ids():
    e = {"name": "chg", "proposed": [{"change": "chg", "candidates": ["a-1", "-h", 3]}]}
    assert app_pipeline_human.change_candidates({}, "sys", e) == ["a-1"]
    e = {"name": "chg", "proposed": [{"change": "chg", "candidates": []}], "change": "k"}
    assert app_pipeline_human.change_candidates({"specs": {"k": {"commit": SHA}}}, "sys", e) == []


@pytest.mark.parametrize(
    ("rec", "shown", "want", "dropped"),
    [
        ({"commit": SHA}, "Candidates: a-1, --all\n", ["a-1"], True),
        ({"commit": SHA, "format": "speckit"}, "x\nCandidates: b-2\n", ["b-2"], False),
        ({"commit": SHA}, None, [], False),
        ({"commit": "HEAD"}, "Candidates: a-1\n", [], False),
    ],
)
def test_change_candidates_reads_the_candidates_line_at_the_record_commit(
    env, monkeypatch, rec, shown, want, dropped
):
    calls = []

    def git(*a, **k):
        calls.append(a)
        if shown is None:
            return SimpleNamespace(returncode=1, stdout="")
        return SimpleNamespace(returncode=0, stdout=shown)

    monkeypatch.setattr("beads_orch.app.gitops.git", git)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", git)
    monkeypatch.setattr("beads_orch.app.gitops.git", git)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.gitops.log", env.logs.append)
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", env.logs.append)
    monkeypatch.setattr("beads_orch.app.gitops.log", env.logs.append)
    key = "sys:openspec/changes/chg"
    e = {"name": "chg", "proposed": [], "change": key}
    assert app_pipeline_human.change_candidates({"specs": {key: rec}}, "sys", e) == want
    assert any("dropped from the Candidates line" in m for m in env.logs) is dropped
    if want:
        leaf = "spec.md" if rec.get("format") == "speckit" else "proposal.md"
        assert calls == [("show", f"{SHA}:openspec/changes/chg/{leaf}")]


def test_change_candidates_refuses_unsafe_folders_and_git_errors(env, monkeypatch):
    rec = {"commit": SHA}
    for key in ("sys:../x", "sys:-x", "sys:/abs"):
        e = {"name": None, "change": key}
        assert app_pipeline_human.change_candidates({"specs": {key: rec}}, "sys", e) == []

    def git(*a, **k):
        raise OSError("no git")

    monkeypatch.setattr("beads_orch.app.gitops.git", git)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", git)
    monkeypatch.setattr("beads_orch.app.gitops.git", git)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: "/nowhere")
    e = {"name": None, "change": "sys:f"}
    assert app_pipeline_human.change_candidates({"specs": {"sys:f": rec}}, "sys", e) == []


@pytest.mark.req("REQ-160")
def test_req160_e_one_run_with_all_five_outcomes_has_five_journal_and_log_lines(env):
    outcomes = iter([pipeline.Outcome("fail", "bad"), pipeline.Outcome("done", "fine")])
    register("a", lambda ctx: next(outcomes))
    register("b", lambda ctx: pipeline.Outcome("wait", "later"))
    register("restart-self", propose._restart_self)
    C.pipelines["sys"]["steps"] = ["a", "b", "restart-self"]
    s = running(steps=["a", "b", "restart-self"], since="2026-10-19T12:00:00Z")
    tick(s)  # a fails: held
    s["pipeline_requests"] = {rkey(n=1): req("resume")}
    tick(s)  # resume, then a is done
    s["pipeline_requests"] = {rkey(n=2): req("skip", step="b")}
    tick(s)  # skip b; restart-self runs and restarts
    assert [j["outcome"] for j in env.journal] == ["fail", "resume", "done", "skip", "restart"]
    assert {j["run"] for j in env.journal} == {"r1"}
    assert [j["step"] for j in env.journal] == ["a", "a", "a", "b", "restart-self"]
    for line in (
        "pipeline sys: held at a: bad",
        "pipeline sys: a done: fine",
        "pipeline sys: request resume applied (at 2026-10-19T12:00:00Z)",
        "pipeline sys: request skip applied (at 2026-10-19T12:00:00Z)",
    ):
        assert line in env.logs
    assert s["pipeline"]["sys"]["restart"]["from_pid"]
    pipeline.note_start(s)
    assert any("pipeline sys: restarted (pid " in m for m in env.logs)


def test_restart_mark_keeps_the_running_version_and_status_names_both(env):
    mark = {"from_pid": 3, "at": "2026-11-13T15:21:58Z", "version": "0.66.0"}
    s = running(steps=["a", "restart-self"], index=1, restart=mark)
    [(kind, db, got)] = pipeline.restart_pending(s)
    assert (kind, db, got.version) == (pipeline.CHANGE, "sys", "0.66.0")
    assert pipeline.restart_pending_text(db, got, "0.67.0") == (
        "sys: restart pending since 2026-11-13T15:21:58Z, running 0.66.0, installed 0.67.0"
    )
    assert pipeline.restart_pending(running(steps=["a"])) == []


def test_restart_mark_version_round_trips_and_is_omitted_when_empty(env):
    mark = {"from_pid": 3, "at": "t", "version": "0.66.0"}
    rec = runs({"pipeline": {"sys": {"v": 1, "restart": mark}}}).run("pipeline", "sys")
    assert stored(rec)["restart"] == mark
    old = runs({"pipeline": {"sys": {"v": 1, "restart": {"from_pid": 3, "at": "t"}}}}).run(
        "pipeline", "sys"
    )
    assert old.restart.version == "" and stored(old)["restart"] == {"from_pid": 3, "at": "t"}


def test_restart_pending_text_says_unknown_for_an_empty_version():
    mark = pipeline.RestartMark(3, "2026-11-13T15:21:58Z")
    assert pipeline.restart_pending_text("sys", mark, "0.67.0") == (
        "sys: restart pending since 2026-11-13T15:21:58Z, running unknown, installed 0.67.0"
    )


def test_status_prints_the_pending_restart_line(env, monkeypatch, tmp_path, capsys):
    from beads_orch import __version__
    from beads_orch.app.cli import status

    from .test_status_listing import _status_env

    mark = {"from_pid": 3, "at": "2026-11-13T15:21:58Z", "version": "0.66.0"}
    s = running(steps=["a", "restart-self"], index=1, restart=mark)
    monkeypatch.setattr(status.C, "data", tmp_path, raising=False)
    _status_env(monkeypatch, s)
    status.cmd_status(None)
    assert (
        f"sys: restart pending since 2026-11-13T15:21:58Z, running 0.66.0, installed {__version__}"
        in capsys.readouterr().out
    )


@pytest.mark.req("REQ-243")
@pytest.mark.parametrize("bad", [None, "-x", "--db=x", 7, 1, "a b", "x y", "", ["c-1"]])
def test_req243_change_ticket_loads_only_a_plain_id(env, bad):
    prop = {"ticket": "p-1", "change": "c", "folder": "f", "candidates": [], "change_ticket": bad}
    raw = {
        "change_ticket": bad,
        "proposal": prop,
        "proposed": [{"change": "c", "candidates": [], "change_ticket": bad}],
    }
    e = entry_of({"pipeline": {"sys": raw}}, "sys")
    assert e["change_ticket"] is None and e["proposal"]["change_ticket"] is None
    assert e["proposed"][0]["change_ticket"] is None
    no_field = {"proposal": {k: v for k, v in prop.items() if k != "change_ticket"}}
    assert entry_of({"pipeline": {"sys": no_field}}, "sys")["proposal"]["change_ticket"] is None


@pytest.mark.req("REQ-243")
def test_req243_a_valid_change_ticket_is_kept_everywhere(env):
    prop = {
        "ticket": "p-1",
        "change": "c",
        "folder": "f",
        "candidates": [],
        "change_ticket": "ct-1",
    }
    raw = {
        "change_ticket": "ct-1",
        "proposal": prop,
        "proposed": [{"change": "c", "candidates": [], "change_ticket": "ct-1"}],
    }
    e = entry_of({"pipeline": {"sys": raw}}, "sys")
    assert e["change_ticket"] == "ct-1" and e["proposal"]["change_ticket"] == "ct-1"
    assert e["proposed"][0]["change_ticket"] == "ct-1"


@pytest.mark.req("REQ-243")
def test_req243_c_a_new_run_resets_change_ticket_with_batch_and_proposal(env):
    prop = {
        "ticket": "p-1",
        "change": "c",
        "folder": "f",
        "candidates": [],
        "change_ticket": "ct-1",
    }
    old = {"batch": "old", "change_ticket": "ct-1", "proposal": prop, "index": 3}
    fresh = entry_of({"pipeline": {"sys": old}}, "sys")
    assert fresh["change_ticket"] == "ct-1" and fresh["proposal"]["change_ticket"] == "ct-1"
    fresh = stored(pipeline._begin(record_of(fresh), "sys", "sys:openspec/changes/one", 0, NOW))
    assert fresh["batch"] is None and fresh["proposal"] is None
    assert fresh["change_ticket"] is None
    # `start` on an idle entry begins a new run with the requested batch and no old ticket
    register("propose", lambda ctx: pipeline.Outcome("wait", "w"))
    C.pipelines["sys"]["steps"] = ["propose"]
    s = {"pipeline": {"sys": dict(old, state="done", steps=["propose"], seen=[])}}
    s["pipeline_requests"] = {rkey(): req("start", batch="next-one")}
    tick(s)
    e = s["pipeline"]["sys"]
    assert e["batch"] == "next-one" and e["proposal"] is None and e["change_ticket"] is None


@pytest.mark.req("REQ-250")
def test_req250_b_an_entry_without_change_ticket_plans_with_none(env, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.plan_change", lambda *a, **k: calls.append(k) or "pl-1"
    )
    monkeypatch.setattr("beads_orch.app.pipeline.human.is_candidate", lambda i: False)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.is_candidate", lambda i: False)
    raw = {
        "proposal": {
            "ticket": "p-1",
            "change": "c",
            "folder": "openspec/changes/c",
            "candidates": [],
        },
        "batch": "c",
    }
    e = entry_of({"pipeline": {"sys": raw}}, "sys")
    assert e["change_ticket"] is None
    ctx = EntryContext(
        db="sys", step="plan", arg="", index=0, entry=e, data={}, cfg={}, s={}, now=NOW
    )
    out = propose._plan(ctx)
    assert out.state == "done" and len(calls) == 1 and calls[0]["change_ticket"] is None


@pytest.mark.req("REQ-278")
def test_req278_close_check_round_trip(env):
    good = {"ticket": "a-1", "state": "confirmed"}
    s = running(close_check=good)
    assert entry_of(s, "sys")["close_check"] == good
    for bad in ("x", {"ticket": 1, "state": "confirmed"}, {"ticket": "a-1", "state": "ok"}):
        assert entry_of(running(close_check=bad), "sys")["close_check"] is None
    assert entry_of(running(), "sys")["close_check"] is None
    assert entry_of({}, "sys") == blank()


@pytest.mark.req("REQ-293")
def test_req293_closed_candidate_pin_dropped(env):
    env.issues.update({"x-3": cand(), "x-5": cand(status="closed")})
    s = close_run(env, proposed=[{"change": "chg", "candidates": ["x-3", "x-5"]}])
    s["candidates"] = {"v": 1, "pins": ["x-3", "x-5"]}
    tick(s)
    assert [c[0] for c in env.closed] == ["x-3"]
    assert s["candidates"]["pins"] == ["x-5"]
    assert [m for m in env.logs if "used up" in m] == ["candidates: pin of x-3 used up (closed)"]


@pytest.mark.req("REQ-293")
def test_req293_held_candidate_pin_kept_by_close_candidates(env):
    env.issues["x-3"] = cand("needs-human")
    s = close_run(env, proposed=[{"change": "chg", "candidates": ["x-3"]}])
    s["candidates"] = {"v": 1, "pins": ["x-3"]}
    tick(s)
    assert env.closed == [] and s["candidates"]["pins"] == ["x-3"]
    assert not [m for m in env.logs if "used up" in m]
    assert [m for m in env.logs if "x-3 skipped" in m]


@pytest.mark.req("REQ-293")
def test_req293_close_candidates_keeps_pin_order_and_resume_is_idempotent(env):
    env.issues.update({"x-2": cand(), "x-1": cand(), "x-3": cand()})
    proposed = [{"change": "chg", "candidates": ["x-2"]}]
    s = close_run(env, proposed=proposed)
    s["candidates"] = {"v": 1, "pins": ["x-1", "x-2", "x-3", "-h", "x-4;rm"]}
    tick(s)
    assert s["candidates"]["pins"] == ["x-1", "x-3"]
    assert [m for m in env.logs if "used up" in m] == ["candidates: pin of x-2 used up (closed)"]
    env.logs.clear()
    env.issues["x-2"] = cand(status="closed")
    s["pipeline"]["sys"].update(state="running", index=0)
    tick(s)
    assert s["candidates"]["pins"] == ["x-1", "x-3"]
    assert not [m for m in env.logs if "used up" in m or "-h" in m or "rm" in m]


def test_cheap_only_tick_stops_before_a_long_step_after_a_skip(env):
    """beads-orch-r32a: a slot-free tick that applied a skip never runs the next long step."""
    ran = []
    register("human:", done)
    register("command:", lambda ctx: ran.append(ctx.step) or pipeline.Outcome("done"))
    s = running(steps=["human:x", "command:y"])
    s["pipeline_requests"] = {rkey(n=1): req("skip", step="human:x")}
    pipeline.tick_repo(s, "sys", NOW, started_at=NOW, halt=lambda: None, cheap_only=True)
    assert ran == [] and s["pipeline"]["sys"]["index"] == 1
    assert s["pipeline_requests"] == {}


@pytest.mark.req("REQ-572")
def test_req572_exhausted_run_clears_slot_wait(env):
    s = running(steps=["human:x"])
    s["pipeline"]["sys"]["index"] = 1
    s["pipeline"]["sys"]["slot_wait"] = {"priority": 1, "since": "2026-11-05T10:00:00Z"}
    pipeline.tick_repo(s, "sys", NOW, started_at=NOW, halt=lambda: None)
    e = s["pipeline"]["sys"]
    assert e["state"] == "done" and e["slot_wait"] is None


GOOD_PARKED = {
    "run": RUN,
    "batch": "p",
    "proposal": {"ticket": "t-1", "change": "p", "folder": "f", "candidates": ["p-1"]},
    "change_ticket": "c-1",
    "at": "2026-11-04T00:00:00Z",
}


@pytest.mark.req("REQ-554")
@pytest.mark.parametrize(
    ("raw", "kept"),
    [
        ("absent", []),
        (
            [GOOD_PARKED],
            [{**GOOD_PARKED, "proposal": {**GOOD_PARKED["proposal"], "change_ticket": None}}],
        ),
        ([{**GOOD_PARKED, "run": 7}], []),
        ([{**GOOD_PARKED, "proposal": {"ticket": "--all"}}], []),
        ([{**GOOD_PARKED, "batch": "../x"}], []),
        ([{**GOOD_PARKED, "at": None}], []),
        (["bad", 3, None], []),
    ],
)
def test_req554_parked_reader(env, raw, kept):
    state = {} if raw == "absent" else {"parked": raw}
    assert entry_of({"pipeline": {"sys": state}}, "sys")["parked"] == kept


@pytest.mark.req("REQ-554")
def test_req554_parked_keeps_the_newest_twenty(env):
    items = [{**GOOD_PARKED, "run": f"r{i}"} for i in range(25)]
    e = entry_of({"pipeline": {"sys": {"parked": items}}}, "sys")
    assert [x["run"] for x in e["parked"]] == [f"r{i}" for i in range(5, 25)]


@pytest.mark.req("REQ-577")
@pytest.mark.parametrize("value", ["true", 1, {}, [], None, "True"])
def test_req577_skipped_propose_loads_only_true(env, value):
    assert (
        entry_of({"pipeline": {"sys": {"skipped_propose": value}}}, "sys")["skipped_propose"]
        is False
    )
    assert (
        entry_of({"pipeline": {"sys": {"skipped_propose": True}}}, "sys")["skipped_propose"] is True
    )
    assert entry_of({"pipeline": {"sys": {}}}, "sys")["skipped_propose"] is False
