"""Unit tests for the ranking ticket request (ADR-0025 Decision 2, REQ-145 (a))."""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app import candidates as cand
from beads_orch.platform.config import C

NOW = datetime(2026, 10, 19, 12, 0, 0, tzinfo=UTC)
STAMP = "2026-10-19T12:00:00Z"


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setattr(cand, "all_dbs", lambda: ["sys", "x"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["sys", "x"])
    monkeypatch.setattr(C, "system", "sys", raising=False)
    monkeypatch.setattr(C, "candidates", {"role": "rank"}, raising=False)
    monkeypatch.setattr(cand, "log", lambda m: logs.append(m))
    logs.clear()
    creates.clear()

    def create(*a):
        creates.append(a)
        return "sys-9"

    monkeypatch.setattr(cand, "bd_create", create)
    monkeypatch.setattr(beads, "open_issues", lambda db: [])


logs: list[str] = []
creates: list[tuple] = []


def _open_state():
    return {"candidates": {"open": {"db": "x", "id": "x-1", "since": "t", "trigger": "r"}}}


def test_req145_a_trigger_one_line():
    cand.request({}, "a\nb" + "c" * 400, NOW)
    assert creates[0][2].splitlines()[-3] == "Trigger: a"


def test_req145_a_open_in_progress_no_create(monkeypatch):
    monkeypatch.setattr(cand, "issue", lambda db, tid: {"status": "in_progress"})
    assert cand.request(_open_state(), "t", NOW) == (False, "x", "x-1")
    assert creates == []


@pytest.mark.parametrize("res", [{"status": "closed"}, {}])
def test_req145_a_closed_or_gone_creates_new(monkeypatch, res):
    monkeypatch.setattr(cand, "issue", lambda db, tid: res)
    s = _open_state()
    assert cand.open_ticket(s) is None and s["candidates"]["open"] is None
    s = _open_state()
    assert cand.request(s, "t", NOW) == (True, "sys", "sys-9")
    assert len(creates) == 1 and s["candidates"]["open"]["id"] == "sys-9"


@pytest.mark.parametrize("exc", [OSError("x"), subprocess.SubprocessError("x"), ValueError("x")])
def test_req145_a_bd_failure_is_open(monkeypatch, exc):
    def boom(db, tid):
        raise exc

    monkeypatch.setattr(cand, "issue", boom)
    assert cand.request(_open_state(), "t", NOW) == (False, "x", "x-1")
    assert creates == []
    assert logs == [f"candidates: could not read ranking ticket x-1: {type(exc).__name__}"]


def test_req145_a_create_failure_propagates(monkeypatch):
    def boom(*a):
        raise OSError("bd")

    monkeypatch.setattr(cand, "bd_create", boom)
    s: dict = {}
    with pytest.raises(OSError):
        cand.request(s, "t", NOW)
    assert s["candidates"]["requested_at"] == STAMP
    assert s["candidates"].get("open") is None


def test_req145_a_open_ticket_none_without_open():
    assert cand.open_ticket({}) is None


def test_req552_request_appends_asked_on_creation_and_not_while_open(monkeypatch):
    s = {"candidates": {"asked": ["a-1"]}}
    assert cand.request(s, "t", NOW, asked=["a-1", "a-2", "a-2"])[0] is True
    assert s["candidates"]["asked"] == ["a-1", "a-2"]
    monkeypatch.setattr(cand, "issue", lambda db, tid: {"status": "open"})
    assert cand.request(s, "t", NOW, asked=["a-3"])[0] is False
    assert s["candidates"]["asked"] == ["a-1", "a-2"]
    big = {"candidates": {"asked": [f"a-{n}" for n in range(200)]}}
    cand.request(big, "t", NOW, asked=["z-1"])
    assert big["candidates"]["asked"][-1] == "z-1" and len(big["candidates"]["asked"]) == 200


def test_req552_a_failed_create_leaves_asked_unchanged(monkeypatch):
    def boom(*a):
        raise OSError("bd down")

    monkeypatch.setattr(cand, "bd_create", boom)
    s = {"candidates": {"asked": ["a-1"]}}
    with pytest.raises(OSError):
        cand.request(s, "t", NOW, asked=["a-2"])
    assert s["candidates"]["asked"] == ["a-1"]
