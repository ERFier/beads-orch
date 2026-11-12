"""The `flag-propagation` subscriber writes one request per target ticket (REQ-668, ADR-0145)."""

from __future__ import annotations

import json

import pytest

from beads_orch.app import propagation
from beads_orch.core.events import ChangePlanned, UnitCreated
from beads_orch.core.units import UnitKind, UnitRef
from beads_orch.platform.config import C

AT = "2026-11-07T10:00:00Z"


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    return tmp_path


def carries(st):
    f = st / "state.json"
    return json.loads(f.read_text(encoding="utf-8")).get("carries", {}) if f.exists() else {}


def created(ticket="app-9", role="archive", parent="app-8", sources="app-1,app-2"):
    data = {"ticket": ticket, "role": role, "sources": sources}
    return UnitCreated(
        UnitRef(UnitKind.TICKET, "app", ticket),
        0,
        AT,
        parent=UnitRef(UnitKind.TICKET, "app", parent),
        data=data,
    )


def planned(tickets="app-9.1,app-9.2"):
    unit = UnitRef(UnitKind.CHANGE, "app", "x")
    return ChangePlanned(unit, 0, AT, data={"epic": "app-9", "tickets": tickets})


@pytest.mark.req("REQ-668")
def test_req668_created_writes_one_request(st):
    propagation.on_event(created())
    ((k, rec),) = carries(st).items()
    assert k == "app:app-9"
    assert {x: rec[x] for x in ("db", "ticket", "role", "parent", "sources")} == {
        "db": "app",
        "ticket": "app-9",
        "role": "archive",
        "parent": "app-8",
        "sources": ["app-1", "app-2"],
    }
    assert rec["at"].endswith("Z")


@pytest.mark.req("REQ-668")
def test_req668_planned_writes_one_request_per_ticket(st):
    propagation.on_event(planned())
    found = carries(st)
    assert sorted(found) == ["app:app-9.1", "app:app-9.2"]
    assert {r["role"] for r in found.values()} == {"planned"}
    assert {r["parent"] for r in found.values()} == {"app-9"}


@pytest.mark.req("REQ-668")
def test_req668_repeated_event_keeps_the_request(st):
    propagation.on_event(created(sources="app-1"))
    first = carries(st)
    propagation.on_event(created(sources="app-2"))
    assert carries(st) == first


@pytest.mark.req("REQ-668")
@pytest.mark.parametrize(
    "event",
    [created(ticket="-x"), created(parent="-p"), created(sources="app-1,-s"), planned("-a")],
)
def test_req668_malformed_id_writes_nothing(st, event):
    propagation.on_event(event)
    assert carries(st) == {}


BAD_IDS = [
    "-x",
    "--flag",
    "a b",
    "a\nb",
    "a\n",
    "a;b",
    "a$(x)",
    "a`x`",
    "a|b",
    "a&b",
    "a'b",
    'a"b',
    "a>b",
    "x" * 201,
]


@pytest.mark.req("REQ-668")
@pytest.mark.parametrize("bad", BAD_IDS)
@pytest.mark.parametrize("where", ["ticket", "parent", "sources", "second_source"])
def test_req668_untrusted_created_ids_make_no_request(st, bad, where):
    if bad.endswith("\n") and "source" in where:
        pytest.skip("a list item is stripped before the check (still a safe id)")
    kw = {"ticket": "app-9", "parent": "app-8", "sources": "app-1"}
    if where == "second_source":
        kw["sources"] = f"app-1,{bad}"
    else:
        kw[where] = bad
    propagation.on_event(created(**kw))
    assert carries(st) == {}


@pytest.mark.req("REQ-668")
@pytest.mark.parametrize("bad", [b for b in BAD_IDS if not b.endswith("\n")])
def test_req668_untrusted_planned_ids_make_no_request(st, bad):
    propagation.on_event(planned(f"app-9.1,{bad}"))
    assert "app:app-9.1" in carries(st)  # the valid ticket of the list is still requested
    assert all(bad not in k and bad != r["ticket"] for k, r in carries(st).items())
    propagation.on_event(
        ChangePlanned(
            UnitRef(UnitKind.CHANGE, "app", "x"), 0, AT, data={"epic": bad, "tickets": "app-5"}
        )
    )
    assert sorted(carries(st)) == ["app:app-9.1"]


@pytest.mark.req("REQ-668")
@pytest.mark.parametrize("role", [None, 5, "", ["archive"]])
def test_req668_untrusted_role_makes_no_request(st, role):
    unit = UnitRef(UnitKind.TICKET, "app", "app-9")
    propagation.on_event(UnitCreated(unit, 0, AT, data={"ticket": "app-9", "role": role}))
    assert carries(st) == {}


@pytest.mark.req("REQ-668")
def test_req668_replayed_created_event_is_one_request(st):
    propagation.on_event(created())
    first = carries(st)
    propagation.on_event(created())
    assert carries(st) == first and len(first) == 1


@pytest.mark.req("REQ-668")
@pytest.mark.parametrize("data", [{}, {"ticket": 5, "sources": 7}, {"ticket": None}])
def test_req668_event_data_of_wrong_types_is_dropped(st, data):
    unit = UnitRef(UnitKind.TICKET, "app", "app-9")
    propagation.on_event(UnitCreated(unit, 0, AT, data={"role": "archive", **data}))
    propagation.on_event(ChangePlanned(unit, 0, AT, data={"epic": 5, "tickets": ["app-1"]}))
    assert carries(st) == {}


@pytest.mark.req("REQ-668")
def test_req668_raising_subscriber_never_stops_the_bus(st):
    from beads_orch.services.events import EventBus, SubscriberRegistry
    from beads_orch.store.outbox import StateOutbox

    seen, logs = [], []

    def boom(event):
        raise RuntimeError("subscriber exploded")

    registry = SubscriberRegistry()
    registry.register("boom", boom, ("UnitCreated",))
    registry.register("flag-propagation", propagation.on_event, ("UnitCreated",))
    registry.register("after", seen.append, ("UnitCreated",))
    bus = EventBus(StateOutbox(log=logs.append), registry, logs.append, lambda: AT)
    bus.publish(created())
    assert list(carries(st)) == ["app:app-9"]  # the subscriber after the raising one still ran
    assert len(seen) == 1
    assert any("boom failed" in line for line in logs)
    bus.publish(created(ticket="app-10"))  # the bus goes on with the next event
    assert sorted(carries(st)) == ["app:app-10", "app:app-9"]


class Recorder:
    """The rows the worker reads and the writes it makes, in memory."""

    def __init__(self, monkeypatch, rows):
        self.writes = []
        monkeypatch.setattr(propagation, "issue", lambda db, tid: rows.get(tid))
        monkeypatch.setattr(propagation, "metadata_support", lambda db: True)
        monkeypatch.setattr(
            propagation, "set_priority", lambda db, t, p: self.writes.append(("prio", t, p))
        )
        monkeypatch.setattr(
            propagation, "set_metadata", lambda db, t, k, v: self.writes.append(("meta", t, k, v))
        )
        monkeypatch.setattr(propagation, "read_back_metadata", lambda *a: True)


def req(role, parent=None, sources=()):
    return {"db": "app", "ticket": "t", "role": role, "parent": parent, "sources": list(sources)}


BAD_PRIORITIES = [True, False, "1", 5, -1, 1.0, None, [0], {}]


@pytest.mark.req("REQ-669")
@pytest.mark.parametrize("bad", BAD_PRIORITIES)
def test_req669_worker_ignores_untrusted_source_and_parent_priorities(monkeypatch, bad):
    rows = {"t": {"priority": 3}, "s": {"priority": bad}, "p": {"priority": bad}}
    rec = Recorder(monkeypatch, rows)
    assert propagation._apply_one({}, req("change-ticket", None, ["s"])) is True
    assert propagation._apply_one({}, req("planned", "p")) is True
    # an unusable source counts as none: the default P2 raises the P3 target, nothing else
    assert rec.writes == [("prio", "t", 2)]


@pytest.mark.req("REQ-669")
@pytest.mark.parametrize("bad", BAD_PRIORITIES[1:])
def test_req669_worker_replaces_an_unusable_target_priority_only_by_a_valid_one(monkeypatch, bad):
    rows = {"t": {"priority": bad}, "p": {"priority": 1}}
    rec = Recorder(monkeypatch, rows)
    propagation._apply_one({}, req("planned", "p"))
    assert rec.writes == [("prio", "t", 1)]


@pytest.mark.req("REQ-671")
@pytest.mark.parametrize("bad", ["True", " true", "TRUE", "yes", "1", 1, None, "", "false"])
def test_req671_worker_carries_no_flag_for_untrusted_metadata(monkeypatch, bad):
    rows = {"t": {"priority": 2}, "s": {"priority": 2, "metadata": {"release_after_merge": bad}}}
    rec = Recorder(monkeypatch, rows)
    propagation._apply_one({}, req("change-ticket", None, ["s"]))
    assert [w for w in rec.writes if w[0] == "meta"] == []


@pytest.mark.req("REQ-671")
@pytest.mark.parametrize(
    "meta", ['{"release_after_merge": "true"}', {"release_after_merge": "true"}]
)
def test_req671_worker_carries_the_exact_string_true_once(monkeypatch, meta):
    rows = {"t": {"priority": 2}, "s": {"priority": 2, "metadata": meta}}
    rec = Recorder(monkeypatch, rows)
    assert propagation._apply_one({}, req("change-ticket", None, ["s"])) is True
    assert rec.writes == [("meta", "t", "release_after_merge", "true")]


@pytest.mark.req("REQ-668")
@pytest.mark.parametrize("row", [None, {"status": "closed", "priority": 4}])
def test_req668_worker_drops_a_missing_or_closed_target_without_a_write(monkeypatch, row):
    rec = Recorder(monkeypatch, {"t": row, "p": {"priority": 0}, "s": {"priority": 0}})
    for role in ("planned", "change-ticket"):
        assert propagation._apply_one({}, req(role, "p", ["s"])) is True
    assert rec.writes == []


@pytest.mark.req("REQ-668")
def test_req668_apply_logs_and_drops_malformed_requests_and_goes_on(monkeypatch, st):
    from beads_orch.store import state

    logs = []
    monkeypatch.setattr(propagation, "log", logs.append)
    monkeypatch.setattr(propagation, "_migrate", lambda s: None)
    monkeypatch.setattr(propagation, "all_dbs", lambda: [])
    monkeypatch.setattr(state, "save_state", lambda s: None)
    rec = Recorder(monkeypatch, {"t": {"priority": 3}, "p": {"priority": 1}})
    good = req("planned", "p")
    s = {
        "carries": {
            "x": "text",
            "y": {"db": "app"},
            "z": {**good, "role": 7},
            "app:t": good,
        }
    }
    propagation.apply(s)
    assert s["carries"] == {}
    assert rec.writes == [("prio", "t", 1)]
    assert sum("dropped a malformed request" in x for x in logs) == 3


@pytest.mark.req("REQ-668")
def test_req668_apply_survives_a_raising_request_and_keeps_it(monkeypatch, st):
    from beads_orch.store import state

    logs = []
    monkeypatch.setattr(propagation, "log", logs.append)
    monkeypatch.setattr(propagation, "_migrate", lambda s: None)
    monkeypatch.setattr(propagation, "all_dbs", lambda: [])
    monkeypatch.setattr(state, "save_state", lambda s: None)
    rec = Recorder(monkeypatch, {"t": {"priority": 3}, "p": {"priority": 1}})
    boom = {**req("planned", "p"), "ticket": "u"}
    monkeypatch.setattr(
        propagation,
        "issue",
        lambda db, tid: (
            (_ for _ in ()).throw(RuntimeError("x"))
            if tid == "u"
            else {"priority": 3 if tid == "t" else 1}
        ),
    )
    s = {"carries": {"app:u": boom, "app:t": req("planned", "p")}}
    propagation.apply(s)
    assert list(s["carries"]) == ["app:u"]
    assert rec.writes == [("prio", "t", 1)]
    assert any("flags: u not carried" in x for x in logs)
