"""The `flag-propagation` subscriber writes one request per target ticket (REQ-668, ADR-0145)."""

from __future__ import annotations

import json

import pytest

from beads_orch.app import propagation
from beads_orch.config import C
from beads_orch.core.events import ChangePlanned, UnitCreated
from beads_orch.core.units import UnitKind, UnitRef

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
