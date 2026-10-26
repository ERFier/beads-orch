"""One ticket's dispatch runs in `_run_ticket_job` with its own state copy (ADR-0046)."""

from __future__ import annotations

import subprocess

import pytest

from beads_orch import kinds, loop
from beads_orch.config import C

TICKET = {"id": "a-1"}


@pytest.fixture
def world(monkeypatch):
    st: dict = {}
    calls: list[tuple] = []
    monkeypatch.setattr(C, "roles", {"r": {"kind": "k"}}, raising=False)
    monkeypatch.setattr(loop, "load_state", lambda: st)
    monkeypatch.setattr(loop, "save_state", lambda s: None)
    monkeypatch.setattr(loop, "log", lambda m: None)
    monkeypatch.setattr(
        loop, "set_status", lambda db, tid, status: calls.append(("status", status))
    )
    monkeypatch.setattr(kinds, "needs_human", lambda db, tid, why: calls.append(("nh", why)))

    def register(proc):
        monkeypatch.setattr(loop, "KINDS", {"k": proc})

    return st, calls, register


def test_req264_ticket_job_writes_and_removes_runs_entry(world):
    st, _, register = world
    seen: list[dict] = []
    register(lambda db, i, role, rc, s: seen.append(dict(loop.load_state().get("runs", {}))))
    assert loop._run_ticket_job("a", TICKET, "r", "9-1") is None
    entry = seen[0]["9-1"]
    assert entry["kind"] == "ticket" and entry["tid"] == "a-1" and entry["merging"] is None
    assert entry["db"] == "a"
    assert not st.get("runs")


def test_ticket_job_called_process_error_needs_human(world):
    st, calls, register = world

    def boom(db, i, role, rc, s):
        raise subprocess.CalledProcessError(1, ["bd"], stderr="x")

    register(boom)
    assert loop._run_ticket_job("a", TICKET, "r", "9-1") is None
    assert calls == [("nh", "dispatcher error, see log")]
    assert not st.get("runs")


def test_ticket_job_install_changed_reopens_and_stops(world):
    st, calls, register = world

    def changed(db, i, role, rc, s):
        raise loop.InstallChanged("a-1", "d")

    register(changed)
    assert loop._run_ticket_job("a", TICKET, "r", "9-1") == "install-changed"
    assert calls == [("status", "open"), ("nh", "installation changed during run of a-1: d")]
    assert not st.get("runs")


def test_ticket_job_keyboard_interrupt_propagates_and_entry_removed(world):
    st, calls, register = world

    def interrupted(db, i, role, rc, s):
        raise KeyboardInterrupt

    register(interrupted)
    with pytest.raises(KeyboardInterrupt):
        loop._run_ticket_job("a", TICKET, "r", "9-1")
    assert not st.get("runs")
    assert calls == []
