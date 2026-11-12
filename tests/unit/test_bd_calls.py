"""Own bd call counting and the bd-calls journal line (REQ-569)."""

from __future__ import annotations

import json
import signal
import time
from types import SimpleNamespace

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app.loop import housekeeping, run
from beads_orch.platform import journal
from beads_orch.platform.config import C


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path / "ws"
    (root / "app" / ".beads").mkdir(parents=True)
    monkeypatch.setattr(C, "root", root, raising=False)
    monkeypatch.setattr(C, "repos", {"app": {"path": "app"}}, raising=False)
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(beads, "_cache", {})
    monkeypatch.setattr(beads, "_cache_owner", None)
    monkeypatch.setattr(beads, "_counts", {})
    monkeypatch.setattr(beads, "_counting", False)
    clock = SimpleNamespace(t=1000.0)
    monkeypatch.setattr(beads.time, "monotonic", lambda: clock.t)
    monkeypatch.setattr(time, "monotonic", lambda: clock.t)

    def fake(cmd, cwd=None, check=True, extra_env=None, timeout=None, **kw):
        clock.t += 2.0  # seconds inside bd
        out = json.dumps([{"id": "app-1"}]) if cmd[1] in ("show", "list", "ready") else ""
        return SimpleNamespace(returncode=0, stdout=out, stderr="", args=cmd)

    monkeypatch.setattr(beads, "sh", fake)
    yield clock
    beads.set_counting(False)


def lines():
    return [x for x in journal.read() if x["type"] == "bd-calls"]


def test_req569_hourly_line(env):
    housekeeping._bd_calls_tick(env.t)
    with beads.pass_cache():
        beads.bd("app", "show", "app-1", js=True)
        beads.bd("app", "show", "app-1", js=True)  # hit
        beads.bd("app", "show", "app-2", js=True)
        beads.bd("app", "show", "app-3", js=True)
        beads.bd("app", "ready", js=True)
        beads.bd("app", "show", "app-1", js=True)  # hit
    last = env.t
    assert housekeeping._bd_calls_tick(last) == last and not lines()
    env.t += 3600
    assert housekeeping._bd_calls_tick(last) == env.t
    (line,) = lines()
    assert line["repo"] == "app" and line["calls"] == {"ready": 1, "show": 3}
    assert line["cache_hits"] == 2
    assert beads.take_counts() == {}  # reset


def test_req569_line_at_stop(env, monkeypatch):
    housekeeping._bd_calls_tick(env.t)
    beads.bd("app", "ready", js=True)
    housekeeping._flush_bd_calls()
    (line,) = lines()
    assert line["repo"] == "app" and line["calls"] == {"ready": 1}
    monkeypatch.setattr(beads, "take_counts", lambda: 1 / 0)
    housekeeping._flush_bd_calls()  # never raises


def test_req569_run_end_switches_counting_off(env, monkeypatch):
    class Sentinel(Exception):
        pass

    def stop(_dir):
        raise Sentinel

    monkeypatch.setattr(C, "raw", {}, raising=False)
    monkeypatch.setattr("beads_orch.app.loop.order.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.loop.run.log", lambda *a, **k: None)
    monkeypatch.setattr(signal, "signal", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery._acquire_lock", lambda path: lambda: None)
    monkeypatch.setattr("beads_orch.app.loop.run._acquire_lock", lambda path: lambda: None)
    monkeypatch.setattr("beads_orch.app.preflight.check", lambda cfg: None)
    monkeypatch.setattr("beads_orch.app.loop.run.write_agent_wrapper", stop)
    beads.set_counting(True)
    beads._count("app", ["show"])

    with pytest.raises(Sentinel):
        run.run(once=True)

    assert beads._counting is False
    assert beads.take_counts() == {}


def test_req569_journal_off(env):
    C.general = {"journal": False}
    housekeeping._bd_calls_tick(env.t)
    beads.bd("app", "ready", js=True)
    assert beads.take_counts() == {}
    env.t += 3600
    housekeeping._bd_calls_tick(0.0)
    housekeeping._flush_bd_calls()
    assert not lines()


def test_req569_wait_and_run_seconds_counted(env, monkeypatch):
    housekeeping._bd_calls_tick(env.t)
    real = beads.sh

    def slow(cmd, **kw):
        env.t += 3.0
        return real(cmd, **kw)

    monkeypatch.setattr(beads, "sh", slow)

    class Slow:
        def __enter__(self):
            env.t += 4.0  # waiting for the lock

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(beads, "_db_lock", lambda db: Slow())
    beads.bd("app", "ready", js=True)
    c = beads.take_counts()["app"]
    assert c["run_s"] == pytest.approx(5.0)
    assert c["wait_s"] == pytest.approx(4.0)
    journal.append_bd_calls(repo="app", calls=c["calls"], cache_hits=0, run_s=5.04, wait_s=4.06)
    (line,) = lines()
    assert line["run_s"] == 5.0 and line["wait_s"] == 4.1
