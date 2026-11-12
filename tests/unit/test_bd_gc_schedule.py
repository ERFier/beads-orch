"""Unit tests for the bd gc schedule at a loop pass start (REQ-564, REQ-565)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.adapters.beads.bd import GcResult
from beads_orch.app.loop import housekeeping
from beads_orch.platform import journal
from beads_orch.platform.config import C

NOW = datetime(2026, 11, 5, 12, 0, 0, tzinfo=UTC)


def _ago(h: float) -> str:
    return (NOW - timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(C, "repos", {"app": {"bd_gc": {"every_h": 24}}, "other": {}}, raising=False)
    calls: list[str] = []
    lines: list[dict] = []
    logged: list[str] = []
    result = {"r": GcResult(True, 1.5, 100, 80, "")}

    def fake_gc(db):
        calls.append(db)
        r = result["r"]
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(beads, "gc", fake_gc)
    monkeypatch.setattr(journal, "append_bd_gc", lambda **kw: lines.append(kw) or True)
    monkeypatch.setattr("beads_orch.app.loop.order.log", logged.append)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", logged.append)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", logged.append)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", logged.append)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", logged.append)
    monkeypatch.setattr("beads_orch.app.loop.run.log", logged.append)
    return calls, lines, logged, result


def _run(s, busy=(), stop=False):
    return housekeeping._run_bd_gc(s, NOW, set(busy), lambda: stop)


def test_req564_first_collection(env):
    calls, lines, _, _ = env
    s: dict = {}
    assert _run(s)
    assert calls == ["app"]
    assert s["bd_gc"]["app"] == {"at": "2026-11-05T12:00:00Z", "ok": True}
    assert lines == [
        {
            "repo": "app",
            "ok": True,
            "duration_s": 1.5,
            "store_before": 100,
            "store_after": 80,
            "reason": None,
        }
    ]


def test_req564_not_yet_due(env):
    s = {"bd_gc": {"app": {"at": _ago(23), "ok": True}}}
    assert not _run(s)
    assert env[0] == []


def test_req564_busy_repo_waits(env):
    s = {"bd_gc": {"app": {"at": _ago(30), "ok": True}}}
    assert not _run(s, busy={"app"})
    assert env[0] == []


def test_req564_overdue_runs_anyway(env):
    s = {"bd_gc": {"app": {"at": _ago(49), "ok": True}}}
    assert _run(s, busy={"app"})
    assert env[0] == ["app"]


def test_req564_stopping(env):
    s: dict = {}
    assert not _run(s, stop=True)
    assert env[0] == [] and "bd_gc" not in s


def test_req564_unconfigured_repo_never_collects(env):
    _run({})
    assert "other" not in env[0]


def test_req565_failure_records_attempt(env):
    calls, lines, _, result = env
    result["r"] = GcResult(False, 2.0, 100, 100, "exit 1")
    s = {"bd_gc": {"app": {"at": _ago(30), "ok": True}}}
    assert _run(s)
    assert s["bd_gc"]["app"] == {"at": "2026-11-05T12:00:00Z", "ok": False}
    assert lines[0]["ok"] is False and lines[0]["reason"] == "exit 1"


def test_req565_no_retry_before_the_interval(env):
    calls, _, _, result = env
    result["r"] = GcResult(False, 2.0, 100, 100, "exit 1")
    s: dict = {}
    _run(s)
    later = NOW + timedelta(hours=1)
    assert not housekeeping._run_bd_gc(s, later, set(), lambda: False)
    assert calls == ["app"]


def test_req565_exception_in_gc_never_stops_the_pass(env):
    _, lines, logged, result = env
    result["r"] = RuntimeError("boom")
    s: dict = {}
    assert _run(s)
    assert s["bd_gc"]["app"] == {"at": "2026-11-05T12:00:00Z", "ok": False}
    assert logged == ["bd gc app failed: RuntimeError"]
    assert lines == []
