"""A held `propose` step with a closed, unmerged proposal can be skipped (beads-orch-bi35j)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from beads_orch import cli, pipeline

STEPS = ["close-candidates", "release", "propose", "approve-proposal", "plan"]
NOW = datetime(2026, 11, 6, 7, 0, tzinfo=UTC)


def _held_entry(children=()):
    """A run held at `propose` (index 2) whose proposal `ct-1.1` is in change `ct-1`."""
    e = pipeline.entry({}, "sys")
    e.update(
        steps=list(STEPS),
        index=2,
        state="held",
        batch="b-1",
        change_ticket="ct-1",
        proposal={
            "ticket": "ct-1.1",
            "change": "b-1",
            "folder": "openspec/changes/b-1",
            "candidates": ["x-1"],
            "change_ticket": "ct-1",
        },
        hold={"step": "propose", "ticket": None, "message": "closed, but not on develop"},
    )
    return e


@pytest.fixture
def bd(monkeypatch):
    """Fake the proposal's status, the change's children and the close calls."""
    out = SimpleNamespace(status="closed", rows=[], closed=[])

    def issue(db, tid):  # the proposal has `out.status`; other tickets are open
        if tid != "ct-1.1":
            return {"id": tid, "status": "open"}
        return {"id": tid, "status": out.status} if out.status else {}

    monkeypatch.setattr(pipeline, "issue", issue)
    monkeypatch.setattr(pipeline, "all_issues", lambda db: out.rows)
    monkeypatch.setattr(pipeline, "bd_close", lambda db, tid, reason: out.closed.append(tid))
    monkeypatch.setattr(pipeline, "log", lambda line: None)
    return out


def test_skip_propose_of_a_closed_proposal_drops_the_record(bd):
    e = _held_entry()
    bd.rows = [{"id": "ct-1"}, {"id": "ct-1.1", "status": "closed"}]
    assert pipeline._apply_one("sys", {"action": "skip", "step": "propose"}, e, NOW) is None
    assert e["proposal"] is None and e["batch"] is None and e["change_ticket"] is None
    assert e["state"] == "done"  # approve-proposal and plan need the proposal: passed with it
    assert bd.closed == ["ct-1"]  # the change held nothing but the proposal


def test_skip_propose_keeps_a_change_with_other_children(bd):
    e = _held_entry()
    bd.rows = [{"id": "ct-1"}, {"id": "ct-1.1", "status": "closed"}, {"id": "ct-1.2"}]
    assert pipeline._apply_one("sys", {"action": "skip", "step": "propose"}, e, NOW) is None
    assert bd.closed == []


def test_skip_propose_with_a_missing_proposal_is_allowed(bd):
    bd.status = None  # bd shows no ticket
    e = _held_entry()
    assert pipeline._apply_one("sys", {"action": "skip", "step": "propose"}, e, NOW) is None
    assert e["proposal"] is None


def test_skip_propose_with_an_open_proposal_is_refused(bd):
    bd.status = "open"
    e = _held_entry()
    why = pipeline._apply_one("sys", {"action": "skip", "step": "propose"}, e, NOW)
    assert why == "close proposal ct-1.1 first"
    assert e["proposal"] is not None and e["index"] == 2 and bd.closed == []


def test_skip_approve_proposal_still_needs_the_proposal_closed_by_hand(bd):
    e = _held_entry()
    e["index"] = 3
    why = pipeline._apply_one("sys", {"action": "skip", "step": "approve-proposal"}, e, NOW)
    assert why == "close proposal ct-1.1 first"


def test_skip_propose_then_the_next_run_chooses_another_batch(bd, monkeypatch):
    e = _held_entry()
    bd.rows = [{"id": "ct-1.1", "status": "closed"}]
    assert pipeline._apply_one("sys", {"action": "skip", "step": "propose"}, e, NOW) is None
    # A new run starts at propose (`_begin` needs a git repo, so it is stubbed here).
    monkeypatch.setattr(pipeline, "C", SimpleNamespace(pipelines={"sys": {"steps": STEPS}}))

    def begin(entry, db, change, at_index, now, **kw):
        entry.update(state="running", index=at_index, steps=list(STEPS), batch=None)

    monkeypatch.setattr(pipeline, "_begin", begin)
    assert pipeline._apply_one("sys", {"action": "start", "batch": "b-2"}, e, NOW) is None
    assert e["batch"] == "b-2" and e["proposal"] is None


def test_cli_refusal_follows_the_proposal_status(bd):
    e = _held_entry()
    s = {"pipeline": {"sys": e}}
    skip = SimpleNamespace(action="skip", step="propose", repo="sys")
    assert cli._pipeline_refusal(skip, s, "sys") is None  # closed: allowed
    bd.status = "open"
    assert cli._pipeline_refusal(skip, s, "sys") == (
        "orch pipeline skip: close proposal ct-1.1 first"
    )
    approve = SimpleNamespace(action="skip", step="approve-proposal", repo="sys")
    e["index"] = 3  # the step is `approve-proposal`; its proposal is closed but still refused
    bd.status = "closed"
    assert cli._pipeline_refusal(approve, s, "sys") == (
        "orch pipeline skip: close proposal ct-1.1 first"
    )
