"""process_rank drops used-up pins before the agent runs (ADR-0056 Decision 3)."""

from __future__ import annotations

import contextlib
import copy
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from beads_orch import candidates
from beads_orch import kinds
from beads_orch.candidates import RankInput


@pytest.mark.req("REQ-293")
def test_req293_ranking_run_drops_spent_pins(monkeypatch):
    seen = SimpleNamespace(logs=[], saved=[], at_agent=None)
    monkeypatch.setattr(kinds, "_select_tool", lambda *a, **k: "tool")
    monkeypatch.setattr(kinds, "set_status", lambda *a: None)
    monkeypatch.setattr(kinds, "claimed", lambda *a: True)
    monkeypatch.setattr(kinds, "snapshot_lease", lambda dbs: contextlib.nullcontext("snap"))
    monkeypatch.setattr(kinds, "all_dbs", lambda: ["sys"])
    monkeypatch.setattr(kinds, "render", lambda *a, **k: "prompt")
    monkeypatch.setattr(kinds, "result_path", lambda snap: "/nowhere/result.json")
    monkeypatch.setattr(kinds, "note_run", lambda st, meta: None)
    monkeypatch.setattr(kinds, "log", seen.logs.append)
    monkeypatch.setattr(kinds, "save_state", lambda s: seen.saved.append(copy.deepcopy(s)))
    monkeypatch.setattr(kinds.candidates, "iso", lambda now: "t")
    monkeypatch.setattr(
        kinds.candidates, "build_input", lambda s, now: RankInput({}, spent=(("x-3", "closed"),))
    )

    class Stop(Exception):
        pass

    def run_agent(*a, **k):
        seen.at_agent = copy.deepcopy(seen.saved[-1])
        raise Stop

    monkeypatch.setattr(kinds, "run_agent", run_agent)
    s = {"index": {}, "tickets": {}, "candidates": {"v": 1, "pins": ["x-3", "x-7"]}}
    with pytest.raises(Stop):
        kinds.process_rank("sys", {"id": "x-9"}, "ranker", {}, s)
    assert seen.at_agent["candidates"]["pins"] == ["x-7"]
    assert "candidates: pin of x-3 used up (closed)" in seen.logs


def test_ranking_ticket_is_created_at_highest_priority(monkeypatch):
    created = []
    monkeypatch.setattr(candidates, "bd_create", lambda *args: created.append(args) or "sys-1")
    monkeypatch.setattr(candidates.C, "system", "sys", raising=False)
    monkeypatch.setattr(candidates.C, "candidates", {"role": "rank"}, raising=False)

    assert candidates.request({}, "test trigger", datetime(2026, 1, 1, tzinfo=UTC)) == (
        True, "sys", "sys-1"
    )
    assert created[0][4] == 0
