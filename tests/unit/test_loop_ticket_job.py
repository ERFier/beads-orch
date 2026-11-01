"""One ticket's dispatch runs in `_run_ticket_job` with its own state copy (ADR-0046)."""

from __future__ import annotations

import subprocess
import threading
import time

import pytest

from beads_orch import kinds, loop, pipeline
from beads_orch.config import C
from beads_orch.state import tstate

TICKET = {"id": "a-1"}


@pytest.fixture
def world(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    calls: list[tuple] = []
    monkeypatch.setattr(C, "roles", {"r": {"kind": "k"}}, raising=False)
    monkeypatch.setattr(loop, "log", lambda m: None)
    monkeypatch.setattr(
        loop, "set_status", lambda db, tid, status: calls.append(("status", status))
    )
    monkeypatch.setattr(
        kinds, "needs_human", lambda db, tid, why, title=None: calls.append(("nh", why))
    )

    def register(proc):
        monkeypatch.setattr(loop, "KINDS", {"k": proc})

    return calls, register


def test_req264_ticket_job_writes_and_removes_runs_entry(world):
    _, register = world
    seen: list[dict] = []
    register(lambda db, i, role, rc, s: seen.append(dict(loop.load_state().get("runs", {}))))
    assert loop._run_ticket_job("a", TICKET, "r", "9-1") is None
    entry = seen[0]["9-1"]
    assert entry["kind"] == "ticket" and entry["tid"] == "a-1" and entry["merging"] is None
    assert entry["db"] == "a"
    assert not loop.load_state().get("runs")


def test_ticket_job_called_process_error_needs_human(world):
    calls, register = world

    def boom(db, i, role, rc, s):
        raise subprocess.CalledProcessError(1, ["bd"], stderr="x")

    register(boom)
    assert loop._run_ticket_job("a", TICKET, "r", "9-1") is None
    assert calls == [("nh", "dispatcher error, see log")]
    assert not loop.load_state().get("runs")


def test_ticket_job_install_changed_reopens_and_stops(world):
    calls, register = world

    def changed(db, i, role, rc, s):
        raise loop.InstallChanged("a-1", "d")

    register(changed)
    assert loop._run_ticket_job("a", TICKET, "r", "9-1") == "install-changed"
    assert calls == [("status", "open"), ("nh", "installation changed during run of a-1: d")]
    assert not loop.load_state().get("runs")


def test_ticket_job_keyboard_interrupt_propagates_and_entry_removed(world):
    calls, register = world

    def interrupted(db, i, role, rc, s):
        raise KeyboardInterrupt

    register(interrupted)
    with pytest.raises(KeyboardInterrupt):
        loop._run_ticket_job("a", TICKET, "r", "9-1")
    assert not loop.load_state().get("runs")
    assert calls == []


def _bump_attempts(db, i, role, rc, s):
    tstate(s, db, i["id"])["attempts"] = 3


def _bump_then_called_process_error(db, i, role, rc, s):
    _bump_attempts(db, i, role, rc, s)
    raise subprocess.CalledProcessError(1, ["bd"], stderr="x")


def _bump_then_install_changed(db, i, role, rc, s):
    _bump_attempts(db, i, role, rc, s)
    raise loop.InstallChanged("a-1", "d")


@pytest.mark.parametrize(
    "proc",
    [_bump_attempts, _bump_then_called_process_error, _bump_then_install_changed],
)
def test_ticket_job_persists_processor_state_changes(world, proc):
    _, register = world
    register(proc)
    loop._run_ticket_job("a", TICKET, "r", "9-1")
    assert tstate(loop.load_state(), "a", "a-1")["attempts"] == 3


@pytest.fixture
def own_state(monkeypatch):
    """The pipeline's in-process record: (running, changed_at); waiting disabled."""
    cond = threading.Condition()
    monkeypatch.setattr(pipeline, "_own_install_cond", cond)
    monkeypatch.setattr(pipeline, "_own_install_running", 0)
    monkeypatch.setattr(pipeline, "_own_install_changed_at", 0.0)
    monkeypatch.setattr(pipeline, "_own_install_after", (("a", 2),))
    monkeypatch.setattr(pipeline, "install_fingerprint", lambda: (("a", 2),))
    monkeypatch.setattr(pipeline, "OWN_INSTALL_WAIT_S", 0.0)
    return monkeypatch


def test_ticket_job_install_changed_by_pipeline_step_is_retried(world, own_state):
    calls, register = world
    comments: list[str] = []
    own_state.setattr(loop, "comment_add", lambda db, tid, text: comments.append(text))

    def changed_during_run(db, i, role, rc, s):
        own_state.setattr(pipeline, "_own_install_changed_at", time.monotonic())
        raise loop.InstallChanged("a-1", "d")

    register(changed_during_run)
    assert loop._run_ticket_job("a", TICKET, "r", "9-1") is None
    assert calls == [("status", "open")]
    assert len(comments) == 1 and "installation changed during run of a-1: d" in comments[0]


@pytest.mark.parametrize(
    "state", ["running-no-change", "changed-before-run", "nothing", "changed-after-step"]
)
def test_ticket_job_install_changed_otherwise_still_needs_human(world, own_state, state):
    calls, register = world
    if state == "running-no-change":
        own_state.setattr(pipeline, "_own_install_running", 1)
    elif state == "changed-before-run":
        own_state.setattr(pipeline, "_own_install_changed_at", time.monotonic() - 1)
    elif state == "changed-after-step":  # step left fp B, the install is fp C at the end
        own_state.setattr(pipeline, "_own_install_changed_at", time.monotonic() + 100)
        own_state.setattr(pipeline, "install_fingerprint", lambda: (("a", 3),))
    register(_bump_then_install_changed)
    assert loop._run_ticket_job("a", TICKET, "r", "9-1") == "install-changed"
    assert calls == [("status", "open"), ("nh", "installation changed during run of a-1: d")]
