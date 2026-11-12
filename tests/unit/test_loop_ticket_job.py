"""One ticket's dispatch runs in `_run_ticket_job` with its own state copy (ADR-0046)."""

from __future__ import annotations

import subprocess

import pytest

from beads_orch.app.loop import common as loop
from beads_orch.app.loop import housekeeping as app_loop_housekeeping
from beads_orch.app.loop import jobs
from beads_orch.app.loop import order as app_loop_order
from beads_orch.app.pipeline import run as pipeline
from beads_orch.platform.config import C
from beads_orch.store.tickets import tickets

TICKET = {"id": "a-1"}


@pytest.fixture
def world(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    calls: list[tuple] = []
    monkeypatch.setattr(C, "roles", {"r": {"kind": "k"}}, raising=False)
    monkeypatch.setattr("beads_orch.app.loop.order.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.run.log", lambda m: None)
    monkeypatch.setattr(
        "beads_orch.app.loop.jobs.set_status",
        lambda db, tid, status: calls.append(("status", status)),
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.run.set_status",
        lambda db, tid, status: calls.append(("status", status)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.needs_human",
        lambda db, tid, why, title=None: calls.append(("nh", why)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.needs_human",
        lambda db, tid, why, title=None: calls.append(("nh", why)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.needs_human",
        lambda db, tid, why, title=None: calls.append(("nh", why)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.needs_human",
        lambda db, tid, why, title=None: calls.append(("nh", why)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.needs_human",
        lambda db, tid, why, title=None: calls.append(("nh", why)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.needs_human",
        lambda db, tid, why, title=None: calls.append(("nh", why)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.delegate.needs_human",
        lambda db, tid, why, title=None: calls.append(("nh", why)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.needs_human",
        lambda db, tid, why, title=None: calls.append(("nh", why)),
    )

    def register(proc):
        monkeypatch.setattr("beads_orch.app.loop.jobs.KINDS", {"k": proc})

    return calls, register


def test_req264_ticket_job_writes_and_removes_runs_entry(world):
    _, register = world
    seen: list[dict] = []
    register(
        lambda db, i, role, rc, s: seen.append(dict(app_loop_order.load_state().get("runs", {})))
    )
    assert jobs._run_ticket_job("a", TICKET, "r", "9-1") is None
    entry = seen[0]["9-1"]
    assert entry["kind"] == "ticket" and entry["tid"] == "a-1" and entry["merging"] is None
    assert entry["db"] == "a"
    assert not app_loop_order.load_state().get("runs")


def test_ticket_job_called_process_error_needs_human(world):
    calls, register = world

    def boom(db, i, role, rc, s):
        raise subprocess.CalledProcessError(1, ["bd"], stderr="x")

    register(boom)
    assert jobs._run_ticket_job("a", TICKET, "r", "9-1") is None
    assert calls == [("nh", "dispatcher error, see log")]
    assert not app_loop_order.load_state().get("runs")


def test_ticket_job_install_changed_reopens_and_stops(world):
    calls, register = world

    def changed(db, i, role, rc, s):
        raise app_loop_housekeeping.InstallChanged("a-1", "d")

    register(changed)
    assert jobs._run_ticket_job("a", TICKET, "r", "9-1") == "install-changed"
    assert calls == [("status", "open"), ("nh", "installation changed during run of a-1: d")]
    assert not app_loop_order.load_state().get("runs")


def test_ticket_job_keyboard_interrupt_propagates_and_entry_removed(world):
    calls, register = world

    def interrupted(db, i, role, rc, s):
        raise KeyboardInterrupt

    register(interrupted)
    with pytest.raises(KeyboardInterrupt):
        jobs._run_ticket_job("a", TICKET, "r", "9-1")
    assert not app_loop_order.load_state().get("runs")
    assert calls == []


def _bump_attempts(db, i, role, rc, s):
    repo = tickets(s)
    repo.put(repo.ticket(db, i["id"]).evolve(attempts=3))


def _bump_then_called_process_error(db, i, role, rc, s):
    _bump_attempts(db, i, role, rc, s)
    raise subprocess.CalledProcessError(1, ["bd"], stderr="x")


def _bump_then_install_changed(db, i, role, rc, s):
    _bump_attempts(db, i, role, rc, s)
    raise app_loop_housekeeping.InstallChanged("a-1", "d")


@pytest.mark.parametrize(
    "proc",
    [_bump_attempts, _bump_then_called_process_error, _bump_then_install_changed],
)
def test_ticket_job_persists_processor_state_changes(world, proc):
    _, register = world
    register(proc)
    jobs._run_ticket_job("a", TICKET, "r", "9-1")
    assert tickets(app_loop_order.load_state()).ticket("a", "a-1").attempts == 3


def test_ticket_job_install_changed_is_never_excused_by_a_pipeline_step(world, monkeypatch):
    calls, register = world
    monkeypatch.setattr(pipeline, "_install_changed", True)  # a command step changed the install
    register(_bump_then_install_changed)
    assert jobs._run_ticket_job("a", TICKET, "r", "9-1") == "install-changed"
    assert calls == [("status", "open"), ("nh", "installation changed during run of a-1: d")]


def test_req663_refused_selected_skips_work(world, monkeypatch):
    _, register = world
    monkeypatch.setattr(C, "roles", {"r": {"kind": "work"}}, raising=False)
    fired: list[str] = []
    monkeypatch.setattr(
        loop.ticketflow, "fire", lambda db, tid, outcome, **k: fired.append(outcome) or None
    )
    monkeypatch.setattr("beads_orch.app.loop.jobs.adopt", lambda s, db, i: None)
    called: list[int] = []
    monkeypatch.setattr("beads_orch.app.loop.jobs.KINDS", {"work": lambda *a: called.append(1)})
    assert jobs._run_ticket_job("a", TICKET, "r", "9-1") is None
    assert fired == ["selected"] and called == []
