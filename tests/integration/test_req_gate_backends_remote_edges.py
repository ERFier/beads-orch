"""REQ-392: edge cases of the remote gate controller (results, the daily cap, the fallbacks).

Cases call `gates.run_gate` on a temporary git repo with scripted `RemoteBackend` classes in
place of `fake-remote`; `gatebackends._sleep` is replaced, so polls are counted and no test waits.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from beads_orch.adapters import gatebackends
from beads_orch.adapters.gatebackends import RemoteBackend
from beads_orch.app import gate as gates
from beads_orch.platform import hooks
from beads_orch.platform.config import C

from . import test_req_gate_backends as base

pytestmark = pytest.mark.component("gate")

_calls, _git, _merge, _use = base._calls, base._git, base._merge, base._use
cfg, fake, repo = base.cfg, base.fake, base.repo  # the fixtures of the controller tests

REMOTE = "fake-remote"
SCRIPT = "script-remote"


@pytest.fixture
def sleeps(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "data" / "state.json", raising=False)
    seen: list[float] = []
    monkeypatch.setattr(gatebackends, "_sleep", seen.append)
    return seen


def _today() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def _runs() -> dict:
    return json.loads(C.state_file.read_text())["remote_runs"]


def _script(monkeypatch, cfg, *, submit=None, poll=None, **options):
    """Register a scripted remote backend; `submit(request)` and `poll(handle)` are the plugin."""
    seen: dict = {"submit": [], "poll": []}

    class Scripted(RemoteBackend):
        def __init__(self, opts):
            self.options = opts

        def available(self):
            return None

        def fingerprint(self, request):
            return ""

        def submit(self, request):
            seen["submit"].append(request)
            return submit(request) if submit else "h-1"

        def poll(self, handle):
            seen["poll"].append(handle)
            if poll is None:
                return {"status": "pass"}
            return poll(handle, len(seen["poll"]))

    monkeypatch.setitem(hooks.GATE_BACKENDS, SCRIPT, Scripted)
    _use(cfg, {"attempt": SCRIPT, "base": SCRIPT}, {SCRIPT: options})
    return seen


@pytest.mark.req("REQ-392")
def test_req392_zero_cap_never_submits(repo, cfg, fake, sleeps):
    _use(cfg, {"base": REMOTE}, {REMOTE: {"max_runs_per_day": 0, "fallback": "ask"}})
    for _ in range(2):
        ok, _why, kind = _merge(repo)
        assert (ok, kind) == (False, "env")
    assert _calls(fake, "submit") == [] and sleeps == []
    assert _runs() == {"db": {REMOTE: {"day": _today(), "count": 0}}}


@pytest.mark.req("REQ-392")
def test_req392_poll_gets_only_the_submitted_handle(repo, cfg, fake, sleeps, monkeypatch):
    seen = _script(
        monkeypatch,
        cfg,
        submit=lambda r: "mine",
        poll=lambda h, n: None if n < 3 else {"status": "pass"},
        poll_s=5,
    )
    assert _merge(repo)[0] is True
    assert seen["poll"] == ["mine"] * 3 and sleeps == [5, 5]


@pytest.mark.req("REQ-392")
def test_req392_pass_for_another_handle_does_not_pass(repo, cfg, fake, sleeps, monkeypatch):
    # A plugin that answers for any handle but the submitted one: nothing ever passes for ours.
    seen = _script(
        monkeypatch,
        cfg,
        submit=lambda r: "mine",
        poll=lambda h, n: {"status": "pass"} if h != "mine" else None,
        queue_timeout_s=10,
        poll_s=5,
        fallback="ask",
    )
    ok, _why, kind = _merge(repo)
    assert (ok, kind) == (False, "env")
    assert set(seen["poll"]) == {"mine"} and len(sleeps) == 2


@pytest.mark.req("REQ-392")
def test_req392_pass_after_the_worktree_moved_is_no_pass(repo, cfg, fake, sleeps, monkeypatch):
    def poll(handle, n):
        _git(repo, "commit", "-q", "--allow-empty", "-m", "moved")  # same tree, other commit
        return {"status": "pass"}

    _script(monkeypatch, cfg, poll=poll)
    ok, _why, _kind = _merge(repo, {})
    assert ok is False


@pytest.mark.req("REQ-392")
@pytest.mark.parametrize("fallback, kind", [("ask", "env"), ("wait", "code")])
def test_req392_poll_raising_falls_back(repo, cfg, fake, sleeps, monkeypatch, fallback, kind):
    def poll(handle, n):
        if n > 2:
            raise RuntimeError("boom")

    monkeypatch.setitem(C.general, "timeout_s", 20)
    seen = _script(monkeypatch, cfg, poll=poll, poll_s=5, fallback=fallback)
    ok, _why, got = _merge(repo)
    assert (ok, got) == (False, kind)
    assert len(seen["submit"]) == 1
    assert len(sleeps) == (2 if fallback == "ask" else 6)


@pytest.mark.req("REQ-392")
@pytest.mark.parametrize("handle", [7, None, "", ["h"], {"h": 1}, True])
def test_req392_non_text_handle_falls_back(repo, cfg, fake, sleeps, monkeypatch, handle):
    seen = _script(monkeypatch, cfg, submit=lambda r: handle, fallback="ask")
    ok, _why, kind = _merge(repo)
    assert (ok, kind) == (False, "env")
    assert seen["poll"] == [] and sleeps == []


@pytest.mark.req("REQ-392")
@pytest.mark.parametrize(
    "fallback, mode",
    [
        (fallback, mode)
        for fallback in ("ask", "wait", "local")
        for mode in ("cap", "submit_error", "no_handle", "dirty")
        if (fallback, mode) != ("ask", "no_handle")  # test_req392_non_text_handle_falls_back
    ],
)
def test_req392_no_fallback_passes_when_remote_never_passes(
    repo, cfg, fake, sleeps, monkeypatch, fallback, mode
):
    # The local fallback runs a failing command, so a pass could only come from the remote.
    monkeypatch.setitem(C.general, "timeout_s", 10)
    cfg["test_command"] = "false"
    options: dict = {"max_runs_per_day": 0} if mode == "cap" else {}
    submit = None
    if mode == "submit_error":
        submit = lambda r: (_ for _ in ()).throw(RuntimeError("boom"))  # noqa: E731
    if mode == "no_handle":
        submit = lambda r: 7  # noqa: E731
    if mode == "dirty":
        (repo / "new.txt").write_text("x\n")
    seen = _script(
        monkeypatch,
        cfg,
        submit=submit,
        poll=lambda h, n: {"status": "pass"},
        fallback=fallback,
        **options,
    )
    ok, _why, _kind = gates.run_gate("db", base._issue("false"), str(repo), merge=True, st={})
    assert ok is False
    assert seen["poll"] == []  # the stub would pass; it was never asked
