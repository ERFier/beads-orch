"""A held `propose` step with a closed, unmerged proposal can be skipped (beads-orch-bi35j)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from beads_orch.app import events
from beads_orch.app.cli import pipeline as cli_pipeline
from beads_orch.app.pipeline import run as pipeline
from beads_orch.core.units import ProposalRecord, RunRequest, RunState
from beads_orch.platform import hooks
from beads_orch.platform.config import C
from beads_orch.store.runs import runs, stored

STEPS = ["close-candidates", "release", "propose", "approve-proposal", "plan"]
NOW = datetime(2026, 11, 6, 7, 0, tzinfo=UTC)


def _held_record(children=()):
    """A run held at `propose` (index 2) whose proposal `ct-1.1` is in change `ct-1`."""
    rec = runs({}).run("pipeline", "sys")
    return rec.evolve(
        steps=tuple(STEPS),
        index=2,
        run_state=RunState.HELD,
        batch="b-1",
        change_ticket="ct-1",
        proposal=ProposalRecord(
            ticket="ct-1.1",
            change="b-1",
            folder="openspec/changes/b-1",
            candidates=("x-1",),
            change_ticket="ct-1",
        ),
    )


@pytest.fixture
def bd(monkeypatch):
    """Fake the proposal's status, the change's children and the close calls."""
    out = SimpleNamespace(status="closed", rows=[], closed=[])

    def issue(db, tid):  # the proposal has `out.status`; other tickets are open
        if tid != "ct-1.1":
            return {"id": tid, "status": "open"}
        return {"id": tid, "status": out.status} if out.status else {}

    monkeypatch.setattr("beads_orch.app.pipeline.run.issue", issue)
    monkeypatch.setattr("beads_orch.app.pipeline.human.issue", issue)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.issue", issue)
    monkeypatch.setattr("beads_orch.app.pipeline.release.issue", issue)
    monkeypatch.setattr(pipeline, "all_issues", lambda db: out.rows)
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.bd_close", lambda db, tid, reason: out.closed.append(tid)
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.bd_close", lambda db, tid, reason: out.closed.append(tid)
    )
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", lambda line: None)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", lambda line: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", lambda line: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", lambda line: None)
    return out


def test_skip_propose_of_a_closed_proposal_drops_the_record(bd):
    bd.rows = [{"id": "ct-1"}, {"id": "ct-1.1", "status": "closed"}]
    why, e = pipeline._apply_one("sys", {"action": "skip", "step": "propose"}, _held_record(), NOW)
    assert why is None
    assert e.proposal is None and e.batch is None and e.change_ticket is None
    assert e.run_state is RunState.DONE  # approve-proposal and plan need the proposal: passed
    assert bd.closed == ["ct-1"]  # the change held nothing but the proposal


def test_skip_propose_keeps_a_change_with_other_children(bd):
    bd.rows = [{"id": "ct-1"}, {"id": "ct-1.1", "status": "closed"}, {"id": "ct-1.2"}]
    why, _ = pipeline._apply_one("sys", {"action": "skip", "step": "propose"}, _held_record(), NOW)
    assert why is None
    assert bd.closed == []


def test_skip_propose_with_a_missing_proposal_is_allowed(bd):
    bd.status = None  # bd shows no ticket
    why, e = pipeline._apply_one("sys", {"action": "skip", "step": "propose"}, _held_record(), NOW)
    assert why is None
    assert e.proposal is None


def test_skip_propose_with_an_open_proposal_is_refused(bd):
    bd.status = "open"
    why, e = pipeline._apply_one("sys", {"action": "skip", "step": "propose"}, _held_record(), NOW)
    assert why == "close proposal ct-1.1 first"
    assert e.proposal is not None and e.index == 2 and bd.closed == []


def test_skip_approve_proposal_still_needs_the_proposal_closed_by_hand(bd):
    e = _held_record().evolve(index=3)
    why, _ = pipeline._apply_one("sys", {"action": "skip", "step": "approve-proposal"}, e, NOW)
    assert why == "close proposal ct-1.1 first"


def test_skip_propose_then_the_next_run_chooses_another_batch(bd, monkeypatch):
    bd.rows = [{"id": "ct-1.1", "status": "closed"}]
    why, e = pipeline._apply_one("sys", {"action": "skip", "step": "propose"}, _held_record(), NOW)
    assert why is None
    # A new run starts at propose (`_begin` needs a git repo, so it is stubbed here).
    _patched = SimpleNamespace(pipelines={"sys": {"steps": STEPS}})
    monkeypatch.setattr("beads_orch.app.pipeline.run.C", _patched)
    monkeypatch.setattr("beads_orch.app.pipeline.human.C", _patched)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.C", _patched)

    def begin(rec, db, change, at_index, now, **kw):
        return rec.evolve(
            run_state=RunState.RUNNING, index=at_index, steps=tuple(STEPS), batch=None
        )

    monkeypatch.setattr("beads_orch.app.pipeline.run._begin", begin)
    monkeypatch.setattr("beads_orch.app.pipeline.propose._begin", begin)
    why, e = pipeline._apply_one("sys", {"action": "start", "batch": "b-2"}, e, NOW)
    assert why is None
    assert e.batch == "b-2" and e.proposal is None


def test_cli_refusal_follows_the_proposal_status(bd):
    e = stored(_held_record())
    s = {"pipeline": {"sys": e}}
    skip = SimpleNamespace(action="skip", step="propose", repo="sys")
    assert cli_pipeline._pipeline_refusal(skip, s, "sys") is None  # closed: allowed
    bd.status = "open"
    assert cli_pipeline._pipeline_refusal(skip, s, "sys") == (
        "orch pipeline skip: close proposal ct-1.1 first"
    )
    approve = SimpleNamespace(action="skip", step="approve-proposal", repo="sys")
    e["index"] = 3  # the step is `approve-proposal`; its proposal is closed but still refused
    bd.status = "closed"
    assert cli_pipeline._pipeline_refusal(approve, s, "sys") == (
        "orch pipeline skip: close proposal ct-1.1 first"
    )


# ---------------------------------------------------------------- REQ-627, REQ-630 (ADR-0135)

AT = "2026-10-19T12:00:00Z"


@pytest.fixture
def tick_env(monkeypatch):
    """One repo `sys` with the steps `a` and `b`; logs are collected, nothing is saved."""
    out = SimpleNamespace(logs=[])
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.run.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.save_state", lambda s: None)
    monkeypatch.setattr(events, "publish", lambda *evs: None)
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: ["sys"])
    monkeypatch.setattr(hooks, "STEP_KINDS", {})
    monkeypatch.setattr(C, "pipelines", {"sys": {"steps": ["a", "b"]}}, raising=False)
    return out


def _running(**fields):
    entry = {"v": 1, "record_version": 3, "seen": [], "run": "r1", "steps": ["a", "b"], "index": 0}
    return {"pipeline": {"sys": {**entry, "state": "running", **fields}}}


def _tick(s):
    return pipeline.tick(s, NOW, started_at=NOW, halt=lambda: None)


@pytest.mark.req("REQ-627")
def test_req627_request_consumed(tick_env):
    hooks.step_kind("a")(lambda ctx: pipeline.Outcome("done", "ok"))
    s = _running()
    runs(s).add_request("pipeline", RunRequest("", "sys", "pause", AT))
    _tick(s)
    assert runs(s).run("pipeline", "sys").is_paused is True
    assert list(runs(s).requests("pipeline", "sys")) == [] and s["pipeline_requests"] == {}
    assert f"pipeline sys: request pause applied (at {AT})" in tick_env.logs
    assert s["pipeline"]["sys"]["index"] == 0  # paused: no step ran


@pytest.mark.req("REQ-630")
def test_req630_plugin_data_kept(tick_env):
    @hooks.step_kind("a")
    def plugin(ctx):
        ctx.data["n"] = 1
        return pipeline.Outcome("done", "ok")

    s = _running()
    _tick(s)
    stored_entry = s["pipeline"]["sys"]
    assert stored_entry["data"]["a"]["n"] == 1
    assert stored_entry["record_version"] > 3


@pytest.mark.req("REQ-630")
def test_req630_plugin_reads_the_entry(tick_env):
    seen = []

    @hooks.step_kind("a")
    def plugin(ctx):
        seen.append((ctx.entry["run"], ctx.entry["version"], ctx.record.run))
        ctx.entry["run"] = "forged"  # a write to the entry is not stored
        return pipeline.Outcome("done", "ok")

    s = _running(version="1.2.3")
    _tick(s)
    assert seen == [("r1", "1.2.3", "r1")]
    assert s["pipeline"]["sys"]["run"] == "r1" and s["pipeline"]["sys"]["version"] == "1.2.3"
