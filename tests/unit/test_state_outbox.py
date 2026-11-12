"""Unit tests for the state.json events outbox (REQ-581, REQ-586, ADR-0122)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from beads_orch.core.events import UnitCreated
from beads_orch.core.units import UnitKind, UnitRef
from beads_orch.platform.config import C
from beads_orch.platform.util import utc_z
from beads_orch.ports.outbox import Entry
from beads_orch.store.outbox import StateOutbox
from beads_orch.store.state import load_state, save_state


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    return tmp_path


def ref(key="a"):
    return UnitRef(UnitKind.TICKET, "db", key)


def entry(key="a", version=1, subs=("s1", "s2"), delivered=(), age_days=0, row=None, data=None):
    at = utc_z(datetime.now(UTC) - timedelta(days=age_days))
    ev = UnitCreated(ref(key), version, at, row=row or {"id": key}, data=data or {"n": 1})
    return Entry(ev.key, ev, tuple(subs), tuple(delivered))


def new(logs=None):
    return StateOutbox((logs if logs is not None else []).append)


def doc(st):
    return json.loads((st / "state.json").read_text(encoding="utf-8"))


def test_entry_survives_save_state_of_older_state(st):
    old = load_state()
    new().add(entry())
    old["tickets"]["t"] = {"v": 1}
    save_state(old)
    d = doc(st)
    assert d["tickets"]["t"] == {"v": 1}
    assert [e.key for e in new().pending()] == [entry().key]


def test_add_twice_and_order_across_restart(st):
    ob = new()
    assert ob.add(entry("a")) is True
    assert ob.add(entry("a")) is False
    assert ob.add(entry("b")) is True
    assert ob.add(entry("c")) is True
    assert [e.event.unit.key for e in new().pending()] == ["a", "b", "c"]


def test_req586_delivered_entry_loses_its_row_and_data(st):
    ob = new()
    e = entry()
    ob.add(e)
    ob.mark(e.key, "s1")
    assert doc(st)["outbox"][e.key]["event"]["row"] == {"id": "a"}
    assert doc(st)["outbox"][e.key]["event"]["data"] == {"n": 1}
    ob.mark(e.key, "s2")
    ob.mark(e.key, "s2")
    stored = doc(st)["outbox"][e.key]
    assert stored["event"]["row"] == {}
    assert stored["event"]["data"] == {}
    assert stored["event"]["unit"] == str(ref())
    assert stored["delivered"] == ["s1", "s2"]
    assert ob.pending() == []


def test_req586_old_entry_removed(st):
    ob = new()
    old, young, pend = entry("o", age_days=8), entry("y", age_days=6), entry("p", age_days=8)
    for e in (old, young, pend):
        ob.add(e)
    for e in (old, young):
        for s in e.subscribers:
            ob.mark(e.key, s)
    ob.prune(utc_z())
    keys = set(doc(st)["outbox"])
    assert keys == {young.key, pend.key}


MISSING = object()


@pytest.mark.parametrize(
    ("holder", "field", "bad"),
    [
        ("event", "name", "Nope"),
        ("event", "version", "x"),
        ("event", "at", "not-a-timestamp"),
        ("event", "data", {"k": ["x"]}),
        ("entry", "seq", MISSING),
        ("entry", "seq", "x"),
        ("entry", "seq", True),
        ("entry", "seq", 0),
    ],
)
def test_req586_unknown_event_name_skipped_and_logged(st, holder, field, bad):
    logs: list[str] = []
    ob = new(logs)
    good = entry("g")
    ob.add(good)
    ob.add(entry("x", age_days=8))
    d = doc(st)
    key = entry("x").key
    stored = d["outbox"][key]
    target = stored["event"] if holder == "event" else stored
    if bad is MISSING:
        del target[field]
    else:
        target[field] = bad
    (st / "state.json").write_text(json.dumps(d), encoding="utf-8")
    assert [e.key for e in ob.pending()] == [good.key]
    assert logs and logs[0].startswith(f"events: skipped stored entry {key}: ")
    ob.prune(utc_z())
    assert key not in doc(st)["outbox"]
    assert good.key in doc(st)["outbox"]


def test_missing_outbox_is_empty_and_highest_version(st):
    ob = new()
    assert ob.pending() == [] and ob.highest_version(ref()) == 0
    (st / "state.json").write_text(json.dumps({"outbox": 5}), encoding="utf-8")
    assert ob.pending() == [] and ob.highest_version(ref()) == 0
    (st / "state.json").write_text("{}", encoding="utf-8")
    d1, d2 = entry("a", 1, subs=("s",)), entry("a", 3)
    ob.add(d1)
    ob.add(d2)
    ob.mark(d1.key, "s")
    assert ob.highest_version(ref("a")) == 3
    assert ob.highest_version(ref("zz")) == 0


def test_req586_skipped_entry_logged_once_per_drain(st):
    logs: list[str] = []
    ob = new(logs)
    ob.add(entry("x"))
    key = entry("x").key
    d = doc(st)
    d["outbox"][key]["event"]["name"] = "Nope"
    (st / "state.json").write_text(json.dumps(d), encoding="utf-8")
    ob.pending()
    ob.prune("2000-01-01T00:00:00Z")  # not old enough to be removed
    ob.pending()
    assert len(logs) == 1
    ob.pending()  # the next drain logs it again
    assert len(logs) == 2


def test_req586_fully_delivered_entry_with_unreadable_at_removed_at_once(st):
    ob = new()
    e = entry("x", subs=("s",))
    ob.add(e)
    d = doc(st)
    d["outbox"][e.key]["event"]["at"] = "not-a-timestamp"
    d["outbox"][e.key]["delivered"] = ["s"]
    (st / "state.json").write_text(json.dumps(d), encoding="utf-8")
    ob.prune(utc_z())
    assert e.key not in doc(st)["outbox"]


def test_req586_mark_leaves_bad_entry_unchanged(st):
    ob = new()
    e = entry("x")
    ob.add(e)
    d = doc(st)
    d["outbox"][e.key]["event"]["name"] = "Nope"
    (st / "state.json").write_text(json.dumps(d), encoding="utf-8")
    before = doc(st)["outbox"][e.key]
    ob.mark(e.key, "s1")
    assert doc(st)["outbox"][e.key] == before
    assert before["delivered"] == []
