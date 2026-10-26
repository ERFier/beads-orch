"""The job's runs entry names the ticket being merged (ADR-0021 Decision 6)."""

from __future__ import annotations

import copy

import pytest

from beads_orch import kinds, state

SENTINEL = object()


@pytest.fixture
def calls(monkeypatch):
    seen = {"saves": 0, "during": None}

    def merge(db, impl, s):
        seen["during"] = copy.deepcopy(s.get("runs", {}).get("j-1"))
        return SENTINEL

    monkeypatch.setattr(kinds, "merge_or_hold", merge)
    monkeypatch.setattr(kinds, "save_state", lambda s: seen.__setitem__("saves", seen["saves"] + 1))
    return seen


ENTRY = {"kind": "ticket", "db": "d", "tid": "r", "pid": 1, "started": "x", "merging": None}


@pytest.fixture(autouse=True)
def job():
    token = state.current_job.set("j-1")
    yield
    state.current_job.reset(token)


def _state():
    return {"runs": {"j-1": dict(ENTRY)}}


def test_marker_set_during_merge_and_cleared(calls):
    s = _state()
    assert kinds._merge_with_marker("d", {"id": "t"}, s) is SENTINEL
    assert calls["during"]["step"] == "merge"
    assert calls["during"]["merging"] == "t"
    assert s["runs"]["j-1"] == ENTRY
    assert calls["saves"] == 2


def test_marker_cleared_when_merge_raises(calls, monkeypatch):
    def boom(db, impl, s):
        raise RuntimeError("x")

    monkeypatch.setattr(kinds, "merge_or_hold", boom)
    s = _state()
    with pytest.raises(RuntimeError):
        kinds._merge_with_marker("d", {"id": "t"}, s)
    assert s["runs"]["j-1"] == ENTRY
    assert calls["saves"] == 2


def test_without_marker_nothing_added(calls):
    s = {}
    assert kinds._merge_with_marker("d", {"id": "t"}, s) is SENTINEL
    assert s == {}
    assert calls["during"] is None
    assert calls["saves"] == 0
