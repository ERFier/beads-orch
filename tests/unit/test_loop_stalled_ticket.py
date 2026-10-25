"""A ticket whose run changes nothing is not picked again within the same pass (beads-orch-myjr)."""

from __future__ import annotations

import signal

import pytest

from beads_orch import loop
from beads_orch import preflight as pf
from beads_orch.config import C

LIMIT = 25  # a regression dispatches forever; fail after this many runs instead of hanging


@pytest.fixture
def world(monkeypatch, tmp_path):
    st: dict = {"tickets": {}}
    rows = {
        "a-1": {"id": "a-1", "status": "open", "labels": ["role:r"], "issue_type": "task"},
        "a-2": {"id": "a-2", "status": "open", "labels": ["role:r"], "issue_type": "task"},
    }
    runs: list[str] = []
    logs: list[str] = []
    behaviour: dict = {}

    def proc(db, i, role, rc, s):
        runs.append(i["id"])
        if len(runs) > LIMIT:
            raise AssertionError("pass spins: ticket re-picked without progress")
        behaviour[i["id"]](i, s)

    def ready():
        return {"a": [dict(r) for r in rows.values() if r["status"] == "open"]}

    def pick(paused, paused_until, s, ready_by_db, **kw):
        for db, rs in ready_by_db.items():
            if rs:
                return db, rs[0], "r"
        return None, None, None

    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "reload_if_changed", lambda: None, raising=False)
    monkeypatch.setattr(C, "pipelines", {}, raising=False)
    monkeypatch.setattr(C, "raw", {}, raising=False)
    monkeypatch.setattr(C, "roles", {"r": {"kind": "k"}}, raising=False)
    monkeypatch.setattr(loop, "KINDS", {"k": proc})
    monkeypatch.setattr(loop, "log", logs.append)
    monkeypatch.setattr(pf, "check", lambda c: None)
    monkeypatch.setattr(loop.secrets, "unresolved", lambda raw, service: [])
    monkeypatch.setattr(loop, "write_agent_wrapper", lambda p: None)
    monkeypatch.setattr(loop, "load_plugins", lambda: None)
    monkeypatch.setattr(loop, "ensure_excludes", lambda: None)
    monkeypatch.setattr(loop, "_orphaned_in_progress", lambda skip_tid=None: [])
    monkeypatch.setattr(loop, "load_state", lambda: st)
    monkeypatch.setattr(loop, "save_state", lambda s: None)
    monkeypatch.setattr(loop, "_expire_pauses", lambda s, n: None)
    monkeypatch.setattr(loop, "pause_entries", lambda s, n: {})
    for name in ("sync_work_packages", "check_changes", "_prune_expedited", "_merge_pending_ready"):
        monkeypatch.setattr(loop, name, lambda *a, **k: None)
    for name in ("_gate_debt", "_summarize_waiting", "_rank_triggers", "_log_dispatch_hold"):
        monkeypatch.setattr(loop, name, lambda *a, **k: None)
    monkeypatch.setattr(loop.specs, "sync_specs", lambda s: None)
    monkeypatch.setattr(loop, "read_ready", ready)
    monkeypatch.setattr(loop, "notify_human_tasks", lambda *a: None)
    monkeypatch.setattr(loop, "issue", lambda db, tid: dict(rows[tid]))
    monkeypatch.setattr(loop, "next_ticket", pick)
    monkeypatch.setattr(loop.pipeline, "tick", lambda *a, **k: None)
    monkeypatch.setattr(loop.pipeline, "note_start", lambda s: None)
    old = signal.getsignal(signal.SIGINT)
    yield rows, st, runs, logs, behaviour
    signal.signal(signal.SIGINT, old)


def test_a_retry_without_a_state_change_is_skipped_for_the_rest_of_the_pass(world):
    rows, st, runs, logs, behaviour = world
    behaviour["a-1"] = lambda i, s: None  # "retry": nothing changes
    behaviour["a-2"] = lambda i, s: rows["a-2"].update(status="closed")
    loop.run(once=True)
    assert runs == ["a-1", "a-2"]
    assert logs.count("a-1: run changed nothing, skipped for the rest of this pass") == 1


def test_a_ticket_that_advances_is_picked_again_in_the_same_pass(world):
    rows, st, runs, logs, behaviour = world
    steps = {"a-1": ["x", "y"]}

    def advance(i, s):
        rows["a-1"]["labels"] = ["role:r", steps["a-1"].pop(0)] if steps["a-1"] else []
        if not steps["a-1"]:
            rows["a-1"]["status"] = "closed"

    behaviour["a-1"] = advance
    behaviour["a-2"] = lambda i, s: rows["a-2"].update(status="closed")
    loop.run(once=True)
    assert runs == ["a-1", "a-1", "a-2"]
    assert not [x for x in logs if "changed nothing" in x]


def test_a_counted_attempt_is_progress(world):
    rows, st, runs, logs, behaviour = world

    def attempt(i, s):
        n = s["tickets"].setdefault("a:a-1", {}).get("attempts", 0) + 1
        s["tickets"]["a:a-1"]["attempts"] = n
        if n == 3:
            rows["a-1"]["status"] = "closed"

    behaviour["a-1"] = attempt
    behaviour["a-2"] = lambda i, s: rows["a-2"].update(status="closed")
    loop.run(once=True)
    assert runs == ["a-1", "a-1", "a-1", "a-2"]
