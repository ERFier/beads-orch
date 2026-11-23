"""REQ-392, REQ-396: the remote gate controller, with `fake-remote` and no real sleeping.

Cases call `gates.run_gate` on a temporary git repo; `gatebackends._sleep` is replaced, so
polls are counted and no test waits.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.adapters import gatebackends
from beads_orch.app import gate as gates
from beads_orch.platform.config import C

from . import test_req_gate_backends as base

pytestmark = pytest.mark.component("gate")

_calls, _git, _issue, _journal = base._calls, base._git, base._issue, base._journal
_merge, _spy_shell, _use = base._merge, base._spy_shell, base._use
cfg, fake, repo = base.cfg, base.fake, base.repo  # the fixtures of the controller tests

REMOTE = "fake-remote"


@pytest.fixture
def sleeps(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "data" / "state.json", raising=False)
    seen: list[float] = []
    monkeypatch.setattr(gatebackends, "_sleep", seen.append)
    return seen


def _remote(cfg, **options):
    _use(cfg, {"attempt": REMOTE, "base": REMOTE}, {REMOTE: options})


def _today() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


@pytest.mark.req("REQ-392")
def test_req392_queue_timeout_asks(repo, cfg, fake, sleeps):
    _remote(cfg, queued=True, queue_timeout_s=10, poll_s=5, fallback="ask")
    ok, _why, kind = _merge(repo)
    assert (ok, kind) == (False, "env")
    assert len(_calls(fake, "poll")) == 3 and sleeps == [5, 5]


@pytest.mark.req("REQ-392")
def test_req392_local_fallback(repo, cfg, fake, sleeps, monkeypatch):
    _remote(cfg, submit_error=True, fallback="local")
    shell = _spy_shell(monkeypatch)
    lines = _journal(monkeypatch)
    assert _merge(repo)[0] is True
    assert len(shell) == 1 and _calls(fake, "poll") == []
    assert [line["fallback_of"] for line in lines] == [REMOTE]


@pytest.mark.req("REQ-396")
def test_req396_fallback_line(repo, cfg, fake, sleeps, monkeypatch):
    _remote(cfg, submit_error=True, fallback="local")
    lines = _journal(monkeypatch)
    _merge(repo)
    (line,) = lines
    assert line["backend"] == "shell" and line["fallback_of"] == REMOTE


@pytest.mark.req("REQ-392")
def test_req392_daily_cap(repo, cfg, fake, sleeps):
    _remote(cfg, max_runs_per_day=1, fallback="ask")
    C.state_file.parent.mkdir(parents=True)
    C.state_file.write_text(
        json.dumps({"remote_runs": {"db": {REMOTE: {"day": _today(), "count": 1}}}})
    )
    ok, _why, kind = _merge(repo)
    assert (ok, kind) == (False, "env")
    assert _calls(fake, "submit") == []


@pytest.mark.req("REQ-392")
def test_req392_cap_counts_and_resets(repo, cfg, fake, sleeps):
    _remote(cfg, max_runs_per_day=5)
    C.state_file.parent.mkdir(parents=True)
    C.state_file.write_text(
        json.dumps({"remote_runs": {"db": {REMOTE: {"day": "2001-01-01", "count": 5}}}})
    )
    assert _merge(repo)[0] is True
    runs = json.loads(C.state_file.read_text())["remote_runs"]
    assert runs == {"db": {REMOTE: {"day": _today(), "count": 1}}}


@pytest.mark.req("REQ-392")
def test_req392_other_commit(repo, cfg, fake, sleeps):
    _remote(cfg)
    st: dict = {}
    assert _merge(repo, st)[0] is True and st["gate_ok"]["commit"] == _git(
        repo, "rev-parse", "HEAD"
    )
    assert _merge(repo, st)[0] is True
    assert len(_calls(fake, "submit")) == 1  # same commit: reused
    _git(repo, "commit", "-q", "--allow-empty", "-m", "same tree")
    assert _merge(repo, st)[0] is True
    assert len(_calls(fake, "submit")) == 2  # same tree, other commit: run again


@pytest.mark.req("REQ-392")
def test_req392_uncommitted_changes(repo, cfg, fake, sleeps):
    _remote(cfg, fallback="ask")
    (repo / "new.txt").write_text("x\n")
    ok, _why, kind = gates.run_gate("db", _issue(), str(repo))
    assert (ok, kind) == (False, "env")
    assert _calls(fake, "submit") == []


@pytest.mark.req("REQ-392")
def test_req392_wait_never_passes(repo, cfg, fake, sleeps, monkeypatch):
    monkeypatch.setitem(C.general, "timeout_s", 20)
    _remote(cfg, queued=True, queue_timeout_s=5, poll_s=5, fallback="wait")
    ok, why, kind = _merge(repo)
    assert (ok, kind) == (False, "code") and "timed out" in why
    assert sum(sleeps) >= 20


@pytest.mark.req("REQ-539")
def test_req539_remote_backend(repo, cfg, fake, sleeps, monkeypatch):
    _remote(cfg)
    monkeypatch.setattr(
        gatebackends, "run_local", lambda *a, **k: pytest.fail("a remote backend has no watch")
    )
    gate_adapter.gate_hang.value = None
    _merge(repo)
    assert gate_adapter.take_hang() == (None, None)
