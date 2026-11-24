"""REQ-394 security cases: `orch gate run` refuses hostile targets and moves nothing.

Refusals run the real `orch` command against the fake `bd` and read its call log; the cases that
need the fake gate plugin reuse the in-process fixtures of `test_req_gate_run`.
"""

from __future__ import annotations

import fcntl
import json
import sys
from pathlib import Path

import pytest

from beads_orch.app import gate as gates
from beads_orch.platform.config import C

from . import test_req_gate_backends as base
from . import test_req_gate_run as run
from .test_req_gate_run import ws  # noqa: F401 - the fixture of the replay cases

pytestmark = pytest.mark.component("gate")

_git, _use, cfg, fake, repo = base._git, base._use, base.cfg, base.fake, base.repo
_run = run._run


@pytest.fixture
def bd_log(tmp_path, monkeypatch):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    return log


def _orch(w, *args, env=None):
    from tests.conftest import run_with_deadline

    return run_with_deadline(
        [sys.executable, "-m", "beads_orch", *args],
        timeout=60,
        what=f"orch {args}",
        cwd=w.sys,
        env=env,
    )


def _bd_calls(log):
    if not log.exists():
        return []
    return [json.loads(x)["argv"] for x in log.read_text().splitlines()]


def _worktrees(w, repo_name="sys"):
    return _git(w.root / repo_name, "worktree", "list")


def _refs(w, repo_name="sys"):
    return _git(w.root / repo_name, "for-each-ref")


@pytest.mark.parametrize("target", ["-x", "--upload-pack=x"])
def test_req394_dashed_target_refused_before_any_call(workspace, bd_log, target):
    w = workspace()
    r = _orch(w, "gate", "run", "--stage", "base", "--", target)
    assert r.returncode == 2
    assert "must not start with '-'" in r.stderr
    assert _bd_calls(bd_log) == []


@pytest.mark.parametrize(
    "target", ["HEAD~1", "refs/heads/../x", "feature/a b", "a b", "no-such-ticket"]
)
def test_req394_hostile_target_refused_and_nothing_moves(workspace, bd_log, tmp_path, target):
    """Refused with exit 2, no state change, and no git call but the read-only ref checks.

    An id-shaped unknown ticket needs one read-only `bd show` to be recognised as unknown; every
    other target fails the id rule (ADR-0021) and reaches no bd call.
    """
    import os

    w = workspace()
    before = (_worktrees(w), _refs(w), (w.sys / ".orchestra").exists())
    trace = tmp_path / "git.trace"
    env = {**os.environ, "GIT_TRACE": str(trace)}
    r = _orch(w, "gate", "run", "--stage", "base", "--repo", "sys", "--", target, env=env)
    assert r.returncode == 2, r.stdout + r.stderr
    git_calls = (
        [x for x in trace.read_text().splitlines() if " git " in x] if trace.exists() else []
    )
    # a branch-shaped target may also be probed by the read-only `rev-parse --verify`
    assert all(("check-ref-format" in x or "rev-parse" in x) for x in git_calls), git_calls
    assert not any("rev-parse" in x for x in git_calls) or target == "no-such-ticket"
    if target == "no-such-ticket":
        # an id-shaped target needs one read-only id lookup to be recognised as unknown
        assert {c[0] for c in _bd_calls(bd_log)} <= {"show"}
    else:
        # not id-shaped (ADR-0021 id rule): refused before any bd call
        assert _bd_calls(bd_log) == []
    assert (_worktrees(w), _refs(w), (w.sys / ".orchestra").exists()) == before


@pytest.mark.parametrize("how", ["raises", "times_out"])
def test_req394_failed_gate_leaves_no_worktree(ws, cfg, monkeypatch, how):  # noqa: F811
    run._feature_branch(ws)
    before = _git(ws, "worktree", "list")
    seen: list[str] = []
    real = gates.replay_gate

    def spy(db, item, path, *args, **kw):
        seen.append(str(path))
        if how == "raises":
            raise RuntimeError("gate blew up")
        return real(db, item, path, *args, **kw)

    monkeypatch.setattr(gates, "replay_gate", spy)
    if how == "raises":
        with pytest.raises(RuntimeError):
            _run("feature/x", "--stage", "base")
    else:
        monkeypatch.setitem(C.general, "timeout_s", 1)
        cfg["test_command"] = "sleep 30"
        assert _run("feature/x", "--stage", "base") == 2
    assert len(seen) == 1 and not Path(seen[0]).exists()
    assert _git(ws, "worktree", "list") == before


def test_req394_runs_beside_a_held_instance_lock(ws, tmp_path, capsys):  # noqa: F811
    lock = C.data / "orch.lock"
    fd = lock.open("w")
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    fd.write('{"pid": 1}')
    fd.flush()
    try:
        assert _run("t-1", "--stage", "attempt") == 0
        assert capsys.readouterr().out.startswith("shell: pass in ")
        assert lock.read_text() == '{"pid": 1}'  # untouched, still held
        with pytest.raises(BlockingIOError):
            other = lock.open("w")
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
    finally:
        fd.close()


def test_req394_unknown_backend_names_it(ws, capsys):  # noqa: F811
    before = run._snapshot(C.data.parent, ws)
    assert _run("t-1", "--stage", "attempt", "--backend", "no-such-backend") == 2
    captured = capsys.readouterr()
    assert "no-such-backend" in captured.out + captured.err
    assert run._snapshot(C.data.parent, ws) == before


def test_req394_named_remote_counts_only_remote_runs(ws, cfg, fake, capsys):  # noqa: F811
    state = C.state_file
    journal = C.data / "journal.jsonl"
    refs, journal_before = _git(ws, "for-each-ref"), journal.read_bytes()
    _use(cfg, {}, {"fake-remote": {}})
    assert _run("t-1", "--stage", "attempt", "--backend", "fake-remote") == 0
    assert "fake-remote: pass in " in capsys.readouterr().out
    assert len(base._calls(fake, "submit")) == 1
    data = json.loads(state.read_text())
    runs = data.pop("remote_runs")
    assert runs["db"]["fake-remote"]["count"] == 1
    assert data == {"tickets": {}}
    assert journal.read_bytes() == journal_before and _git(ws, "for-each-ref") == refs


@pytest.mark.parametrize(
    ("outcome", "code"), [("pass", 0), ("fail", 1), ("env", 2), ("timeout", 2)]
)
def test_req394_exit_codes(ws, cfg, fake, capsys, outcome, code):  # noqa: F811
    _use(cfg, {}, {"fake-local": {"outcome": outcome}})
    assert _run("t-1", "--stage", "attempt", "--backend", "fake-local") == code
    status = {"pass": "pass", "fail": "fail", "env": "env", "timeout": "timeout"}[outcome]
    assert capsys.readouterr().out.startswith(f"fake-local: {status} in ")
    assert base._calls(fake, "argv")  # the registered fake backend ran
