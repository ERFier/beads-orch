"""The flag-propagation worker applies requests once per pass (REQ-668, REQ-669, ADR-0145)."""

from __future__ import annotations

import json

import pytest

from beads_orch.app import propagation
from beads_orch.config import C
from beads_orch.core.events import UnitCreated
from beads_orch.core.units import UnitKind, UnitRef


@pytest.fixture
def ws(workspace):
    return workspace(single=True)


def _state_file(ws):
    return ws.sys / ".orchestra" / "state.json"


def _state(ws):
    f = _state_file(ws)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def _seed(ws, **sections):
    f = _state_file(ws)
    f.parent.mkdir(parents=True, exist_ok=True)
    doc = _state(ws)
    doc.update(sections)
    f.write_text(json.dumps(doc), encoding="utf-8")


def _ticket(ws, prio, parent=None):
    args = ["create", "T", "-t", "task", "-p", str(prio)]
    if parent:
        args += ["--parent", parent]
    return ws.bd("app", *args)["id"]


def _prio(ws, tid):
    return ws.issues("app")[tid]["priority"]


def _request(db, ticket, role, parent=None, sources=()):
    return {
        f"{db}:{ticket}": {
            "db": db,
            "ticket": ticket,
            "role": role,
            "parent": parent,
            "sources": list(sources),
            "at": "2026-11-07T10:00:00Z",
        }
    }


def _change(epic, **extra):
    return {"app:openspec/changes/x": {"format": "openspec", "epic": epic, **extra}}


def _deliver(ws, monkeypatch, ticket):
    monkeypatch.setattr(C, "data", ws.sys / ".orchestra", raising=False)
    monkeypatch.setattr(C, "state_file", _state_file(ws), raising=False)
    unit = UnitRef(UnitKind.TICKET, "app", ticket)
    data = {"ticket": ticket, "role": "change-ticket", "sources": ""}
    propagation.on_event(UnitCreated(unit, 0, "2026-11-07T10:00:00Z", data=data))


def test_req668_applied_at_next_pass(ws, monkeypatch):
    tid = _ticket(ws, 2)
    _deliver(ws, monkeypatch, tid)
    assert list(_state(ws)["carries"]) == [f"app:{tid}"]
    ws.orch("run", "--once")
    assert _state(ws)["carries"] == {}


def test_req668_bd_fails(ws, monkeypatch):
    epic = _ticket(ws, 1)
    tid = _ticket(ws, 2)
    _seed(ws, carries=_request("app", tid, "planned", epic))
    monkeypatch.setenv("FAKE_BD_FAIL", f"update {tid}")
    out = ws.orch("run", "--once")
    assert f"flags: {tid} not carried: bd failed; retried next pass" in out
    assert list(_state(ws)["carries"]) == [f"app:{tid}"]
    monkeypatch.delenv("FAKE_BD_FAIL")
    ws.orch("run", "--once")
    assert _state(ws)["carries"] == {}
    assert _prio(ws, tid) == 1


def test_req668_older_state(ws):
    epic = _ticket(ws, 1)
    arc = _ticket(ws, 2, epic)
    _seed(ws, specs=_change(epic, archive_ticket=arc))
    assert "carries" not in _state(ws)
    ws.orch("run", "--once")
    (rec,) = _state(ws)["carries"].values()
    assert (rec["db"], rec["ticket"], rec["role"], rec["parent"]) == ("app", arc, "archive", epic)
    assert _prio(ws, arc) == 1


def test_req669_planned_tickets_raised(ws):
    epic = _ticket(ws, 1)
    planned = _ticket(ws, 2, epic)
    _seed(ws, carries=_request("app", planned, "planned", epic))
    out = ws.orch("run", "--once")
    assert _prio(ws, planned) == 1
    assert f"{planned}: priority 2 -> 1 (from {epic})" in out


@pytest.mark.parametrize("role", ["archive", "test-debt", "resolution"])
def test_req669_archive_follows_a_later_rise(ws, role):
    epic = _ticket(ws, 2)
    tid = _ticket(ws, 2, epic)
    _seed(
        ws,
        specs=_change(epic),
        carries=_request("app", tid, role, epic),
    )
    ws.orch("run", "--once")
    assert _prio(ws, tid) == 2
    ws.bd("app", "update", epic, "--priority", "1")
    ws.orch("run", "--once")
    assert _prio(ws, tid) == 1
    assert list(_state(ws)["carries"]) == [f"app:{tid}"]  # standing: kept while open


def test_req669_resolution_of_expedited_change(ws):
    epic = _ticket(ws, 2)
    tid = _ticket(ws, 3, epic)
    _seed(ws, specs=_change(epic), carries=_request("app", tid, "resolution", epic))
    (ws.root / "app" / "openspec" / "changes" / "x").mkdir(parents=True)
    ws.orch("expedite", "--change", "x")
    ws.orch("run", "--once")
    assert _prio(ws, tid) == 0


def test_a_failing_worker_never_stops_the_loop(ws, monkeypatch):
    tid = _ticket(ws, 2)
    _seed(ws, carries={"app:" + tid: "not a dict", "bad": {"db": "app"}})
    out = ws.orch("run", "--once")
    assert "flags: dropped a malformed request" in out
    assert _state(ws)["carries"] == {}
