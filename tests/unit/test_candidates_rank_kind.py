"""process_rank drops used-up pins before the agent runs (ADR-0056 Decision 3)."""

from __future__ import annotations

import contextlib
import copy
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch import kinds
from beads_orch.adapters.beads import bd as beads
from beads_orch.app import candidates
from beads_orch.core.candidates import RankInput
from beads_orch.core.units import RankingState
from beads_orch.store.ranking import ranking as ranking_repo
from tests.unit.test_prompts import _render_in_process


def test_req501_ranker_prompt_bug_contract(tmp_path):
    prompt = _render_in_process(tmp_path, "ranker.md")
    assert prompt.splitlines()[0] == (
        "You are the **candidate ranker** of this workspace (ticket x-1). "
        "You rank and batch the open OpenSpec candidates below and propose housekeeping. "
        "You change NOTHING."
    )
    assert "## Bugs" not in prompt and "$RANK_DETAILS" in prompt
    (tmp_path / "b").mkdir()
    bugs = _render_in_process(tmp_path / "b", "ranker-bugs.md")
    assert bugs.splitlines()[0].startswith("You are the **bug folder** of this workspace")
    for field in ("fold", "bug_batches", "triage", "overlaps", "design-sized", "bugs"):
        assert f'"{field}"' in bugs


@pytest.mark.req("REQ-293")
def test_req293_ranking_run_drops_spent_pins(monkeypatch):
    seen = SimpleNamespace(logs=[], saved=[], at_agent=None)
    monkeypatch.setattr(kinds, "_select_tool", lambda *a, **k: "tool")
    monkeypatch.setattr(kinds, "set_status", lambda *a: None)
    monkeypatch.setattr(kinds, "claimed", lambda *a: True)
    monkeypatch.setattr(
        kinds, "snapshot_lease", lambda dbs: contextlib.nullcontext(Path("/nowhere/snap"))
    )
    monkeypatch.setattr(kinds, "all_dbs", lambda: ["sys"])
    monkeypatch.setattr(kinds, "render", lambda *a, **k: "prompt")
    monkeypatch.setattr(kinds, "result_path", lambda snap: Path("/nowhere/result.json"))
    monkeypatch.setattr(kinds, "note_run", lambda rec, meta: rec)
    monkeypatch.setattr(kinds, "log", seen.logs.append)
    monkeypatch.setattr(kinds, "save_state", lambda s: seen.saved.append(copy.deepcopy(s)))
    monkeypatch.setattr(kinds.candidates, "iso", lambda now: "t")
    monkeypatch.setattr(kinds.candidates, "gather_rows", lambda: [])
    monkeypatch.setattr(
        kinds.candidates,
        "build_final_input",
        lambda *a, **k: RankInput({"candidates": [{}]}, spent=(("x-3", "closed"),)),
    )
    monkeypatch.setattr(kinds.candidates, "build_bug_input", lambda *a, **k: RankInput({}))
    monkeypatch.setattr(kinds.candidates, "write_details", lambda *a: [])
    monkeypatch.setattr(kinds.candidates, "clear_details", lambda *a: None)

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


def test_req145_a_creates_when_none_open(monkeypatch):
    created = []
    monkeypatch.setattr(candidates, "bd_create", lambda *a: created.append(a) or "sys-9")
    monkeypatch.setattr(beads, "open_issues", lambda db: [])
    monkeypatch.setattr(candidates, "all_dbs", lambda: ["sys", "x"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["sys", "x"])
    monkeypatch.setattr(candidates.C, "system", "sys", raising=False)
    monkeypatch.setattr(candidates.C, "candidates", {"role": "rank"}, raising=False)
    now = datetime(2026, 10, 19, 12, 0, 0, tzinfo=UTC)
    stamp = "2026-10-19T12:00:00Z"
    s: dict = {}
    assert candidates.request(s, "requested", now) == (True, "sys", "sys-9")
    assert created == [
        (
            "sys",
            "Rank the open OpenSpec candidates",
            "orch ranks the open candidates (label openspec-candidate) of this workspace "
            "and stores the result; see `orch candidates`.\n\nTrigger: requested"
            "\n\norch-key: rank-candidates",
            ["role:rank"],
            0,
            None,
            "chore",
        )
    ]
    c = s["candidates"]
    assert c["requested_at"] == stamp and c["v"] == 1
    assert c["open"] == {"db": "sys", "id": "sys-9", "since": stamp, "trigger": "requested"}


def _pending_run(**over):
    run = {
        "state": "running",
        "change": "sys:a",
        "name": "a",
        "steps": ["merge", "close-candidates", "plan"],
        "index": 1,
    }
    return {"sys": {**run, **over}}


@pytest.mark.parametrize(
    ("pipeline", "left_out"),
    [
        (_pending_run(), True),  # close-candidates still to run: the window after the merge
        (_pending_run(index=2), False),  # it ran and kept the candidate open (partly covered)
        (_pending_run(state="done"), False),
        ({}, False),
    ],
)
def test_merged_candidates_leave_out_only_before_close_candidates(monkeypatch, pipeline, left_out):
    monkeypatch.setattr(kinds, "change_candidate_ids", lambda s, db, k: [f"{k[-1]}-1"])
    s = {
        "specs": {"sys:a": {"done": True}, "sys:b": {"done": False}, "bad": {"done": True}},
        "pipeline": pipeline,
    }
    assert kinds._merged_candidates(s) == ({("sys", "a-1")} if left_out else set())


@pytest.mark.req("REQ-626")
def test_req626_ranking_states_through_the_rank_kind(monkeypatch):
    """A rank ticket opened over a stored ranking: `ranking`; once it closes: `ranked`."""
    seen = SimpleNamespace(states=[], closed=[])
    monkeypatch.setattr(kinds, "_select_tool", lambda *a, **k: "tool")
    monkeypatch.setattr(kinds, "set_status", lambda *a: None)
    monkeypatch.setattr(kinds, "claimed", lambda *a: True)
    monkeypatch.setattr(kinds, "all_dbs", lambda: ["sys"])
    monkeypatch.setattr(
        kinds, "snapshot_lease", lambda dbs: contextlib.nullcontext(Path("/nowhere/snap"))
    )
    monkeypatch.setattr(kinds, "log", lambda m: None)
    monkeypatch.setattr(kinds.C, "candidates", {"autonomy": 0}, raising=False)
    monkeypatch.setattr(kinds, "save_state", lambda s: None)
    monkeypatch.setattr(kinds, "notify_event", lambda *a, **k: None)
    monkeypatch.setattr(kinds, "bd_close", lambda db, tid, why: seen.closed.append(tid))
    monkeypatch.setattr(kinds.candidates, "all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["sys"])
    monkeypatch.setattr(kinds.candidates, "iso", lambda now: "t1")
    monkeypatch.setattr(kinds.candidates, "gather_rows", lambda: [])
    monkeypatch.setattr(kinds.candidates, "build_final_input", lambda *a, **k: RankInput({}))
    monkeypatch.setattr(kinds.candidates, "build_bug_input", lambda *a, **k: RankInput({}))
    batch = {"name": "b1", "candidates": ["x-1"], "size": "S", "blocked_by": [], "reason": ""}
    monkeypatch.setattr(
        kinds.candidates,
        "combine",
        lambda *a: (candidates.Ranking([batch], [], {"x-1": "sys"}), []),
    )
    real_store = candidates.store

    def store(s, *a, **k):
        seen.states.append(ranking_repo(s).ranking().state)  # the ticket is open while it stores
        return real_store(s, *a, **k)

    monkeypatch.setattr(kinds.candidates, "store", store)
    s = {"index": {}, "tickets": {}, "candidates": {"v": 1, "at": "t0", "ticket": "sys-1"}}
    assert ranking_repo(s).ranking().state is RankingState.RANKED
    kinds.process_rank("sys", {"id": "sys-9"}, "ranker", {}, s)
    rec = ranking_repo(s).ranking()
    assert seen.states == [RankingState.RANKING]
    assert seen.closed == ["sys-9"]
    assert rec.state is RankingState.RANKED and rec.open is None and rec.ticket == "sys-9"
