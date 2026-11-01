"""loop._rank_triggers and its place in the loop (ADR-0025 Decision 9, REQ-145 (c))."""

from __future__ import annotations

import signal
from datetime import UTC, datetime

import pytest

from beads_orch import candidates, loop
from beads_orch.config import C

NOW = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)


@pytest.fixture
def logs(monkeypatch):
    out: list[str] = []
    monkeypatch.setattr(loop, "log", out.append)
    monkeypatch.setattr(loop, "save_state", lambda s: None)
    monkeypatch.setattr(C, "candidates", {"role": "rank", "every_h": 1}, raising=False)
    return out


@pytest.mark.parametrize("exc", [RuntimeError("boom"), ValueError("x"), KeyError("k"), OSError()])
def test_req145_c_a_due_that_raises_is_logged_and_not_propagated(monkeypatch, logs, exc):
    def due(*a, **k):
        raise exc

    monkeypatch.setattr(candidates, "due", due)
    loop._rank_triggers({}, NOW)
    assert logs == [f"candidates: trigger failed: {type(exc).__name__}"]


def test_req145_c_a_failing_request_is_logged_and_the_state_is_still_saved(monkeypatch, logs):
    saved = []
    monkeypatch.setattr(loop, "save_state", lambda s: saved.append(1))

    def request(*a, **k):
        raise OSError("bd gone")

    monkeypatch.setattr(candidates, "request", request)
    monkeypatch.setattr(candidates, "all_dbs", lambda: ["sys"], raising=False)
    loop._rank_triggers({}, NOW)
    assert logs == ["candidates: trigger failed: OSError"]
    assert saved == [1]


def test_req145_c_a_stop_request_skips_the_step(monkeypatch, tmp_path):
    """loop.run calls _rank_triggers only while no stop is requested."""
    import beads_orch.preflight as pf

    calls: list[str] = []
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "reload_if_changed", lambda: None, raising=False)
    monkeypatch.setattr(C, "pipelines", {}, raising=False)
    monkeypatch.setattr(C, "raw", {}, raising=False)
    monkeypatch.setattr(loop, "log", lambda m: None)
    monkeypatch.setattr(pf, "check", lambda c: None)
    monkeypatch.setattr(loop.secrets, "unresolved", lambda raw, service: [])
    monkeypatch.setattr(loop, "write_agent_wrapper", lambda p: None)
    monkeypatch.setattr(loop, "load_plugins", lambda: None)
    monkeypatch.setattr(loop, "ensure_excludes", lambda: None)
    monkeypatch.setattr(loop, "_orphaned_in_progress", lambda skip_tid=None: [])
    monkeypatch.setattr(loop, "_claimed_in_progress", lambda open_by_db=None: [])
    monkeypatch.setattr(loop, "load_state", lambda: {})
    monkeypatch.setattr(loop, "save_state", lambda s: None)
    monkeypatch.setattr(loop, "_expire_pauses", lambda s, n: None)
    monkeypatch.setattr(loop, "pause_entries", lambda s, n: {})
    monkeypatch.setattr(loop, "_sync_review_requests", lambda s: False)
    for name in ("sync_work_packages", "check_changes", "_prune_expedited"):
        monkeypatch.setattr(loop, name, lambda *a, **k: None)
    monkeypatch.setattr(loop, "_sync_review_requests", lambda s: False)
    monkeypatch.setattr(loop, "_merge_queues", lambda s: [])
    monkeypatch.setattr(loop.specs, "sync_specs", lambda s: None)
    monkeypatch.setattr(loop, "read_ready", lambda: {})
    monkeypatch.setattr(loop, "notify_human_tasks", lambda *a: None)
    monkeypatch.setattr(loop, "next_ticket", lambda *a, **k: (None, None, None))
    monkeypatch.setattr(loop, "_rank_triggers", lambda s, now: calls.append("rank"))
    monkeypatch.setattr(loop.pipeline, "pipeline_repos", lambda: [])

    def summarize(s, stop, halt=None, **kw):
        calls.append("summarize")
        if stop_first[0]:
            halt()

    monkeypatch.setattr(loop, "_summarize_waiting", summarize)
    old = signal.getsignal(signal.SIGINT)
    try:
        stop_first = [False]
        loop.run(once=True)
        assert calls == ["summarize", "rank"]
        calls.clear()
        stop_first[0] = True
        loop.run(once=True)
        assert calls == ["summarize"]
    finally:
        signal.signal(signal.SIGINT, old)
