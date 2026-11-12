"""The job's runs entry names the ticket being merged (ADR-0021 Decision 6)."""

from __future__ import annotations

import copy

import pytest

from beads_orch.app.loop import merges
from beads_orch.store import state

ENTRY = {"kind": "merge", "db": "d", "pid": 1, "started": "x", "merging": None}


@pytest.fixture
def saves(monkeypatch):
    seen = {"saves": 0}
    monkeypatch.setattr(
        "beads_orch.app.loop.order.save_state",
        lambda s: seen.__setitem__("saves", seen["saves"] + 1),
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.save_state",
        lambda s: seen.__setitem__("saves", seen["saves"] + 1),
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.recovery.save_state",
        lambda s: seen.__setitem__("saves", seen["saves"] + 1),
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.save_state",
        lambda s: seen.__setitem__("saves", seen["saves"] + 1),
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.jobs.save_state",
        lambda s: seen.__setitem__("saves", seen["saves"] + 1),
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.run.save_state", lambda s: seen.__setitem__("saves", seen["saves"] + 1)
    )
    return seen


@pytest.fixture(autouse=True)
def job():
    token = state.current_job.set("j-1")
    yield
    state.current_job.reset(token)


def _state():
    return {"runs": {"j-1": dict(ENTRY)}}


def test_marker_set_during_merge_and_cleared(saves):
    s = _state()
    with merges._merging(s, "t"):
        during = copy.deepcopy(s["runs"]["j-1"])
    assert during["step"] == "merge"
    assert during["merging"] == "t"
    assert s["runs"]["j-1"] == ENTRY
    assert saves["saves"] == 2


def test_marker_cleared_when_merge_raises(saves):
    s = _state()
    with pytest.raises(RuntimeError), merges._merging(s, "t"):
        raise RuntimeError("x")
    assert s["runs"]["j-1"] == ENTRY
    assert saves["saves"] == 2


def test_without_marker_nothing_added(saves):
    s = {}
    with merges._merging(s, "t"):
        pass
    assert s == {}
    assert saves["saves"] == 0
