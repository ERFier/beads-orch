"""REQ-394: `orch gate run` replays a stage's gate and moves nothing.

Cases parse the command line with `cli.build_parser` and call its handler on a temporary git
repo with the fake gate plugin of `test_req_gate_backends`; the ticket lookup is replaced.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from beads_orch.app import gate as gates
from beads_orch.app.cli import parser
from beads_orch.platform.config import C

from . import test_req_gate_backends as base

pytestmark = pytest.mark.component("gate")

_calls, _git, _use = base._calls, base._git, base._use
cfg, fake, repo = base.cfg, base.fake, base.repo  # the fixtures of the controller tests

ITEM = {"id": "t-1", "title": "x", "description": "TEST: true"}


@pytest.fixture
def ws(repo, cfg, fake, tmp_path, monkeypatch):
    monkeypatch.setattr(C, "root", tmp_path, raising=False)
    cfg["path"] = "r"
    monkeypatch.setattr(C, "wt_root", tmp_path / "wt", raising=False)
    monkeypatch.setattr(C, "tmp_root", tmp_path / "tmp", raising=False)
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "data" / "state.json", raising=False)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "state.json").write_text('{"tickets": {}}')
    (tmp_path / "data" / "journal.jsonl").write_text('{"kind": "gate"}\n')

    def boom(**kw):
        raise AssertionError("a gate replay must not journal")

    monkeypatch.setattr(gates, "journal_gate", boom)
    monkeypatch.setattr(
        "beads_orch.app.cli.checks.find_db", lambda tid, state=None: "db" if tid == "t-1" else None
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.show.find_db", lambda tid, state=None: "db" if tid == "t-1" else None
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.pipeline.find_db",
        lambda tid, state=None: "db" if tid == "t-1" else None,
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.control.find_db", lambda tid, state=None: "db" if tid == "t-1" else None
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.approve.find_db", lambda tid, state=None: "db" if tid == "t-1" else None
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.setup.find_db", lambda tid, state=None: "db" if tid == "t-1" else None
    )
    monkeypatch.setattr("beads_orch.app.cli.checks.issue", lambda db, tid: dict(ITEM))
    monkeypatch.setattr("beads_orch.app.cli.show.issue", lambda db, tid: dict(ITEM))
    monkeypatch.setattr("beads_orch.app.cli.pipeline.issue", lambda db, tid: dict(ITEM))
    monkeypatch.setattr("beads_orch.app.cli.candidates.issue", lambda db, tid: dict(ITEM))
    monkeypatch.setattr("beads_orch.app.cli.approve.issue", lambda db, tid: dict(ITEM))
    monkeypatch.setattr("beads_orch.app.cli.questions.issue", lambda db, tid: dict(ITEM))
    _git(repo, "worktree", "add", "-q", "-b", "feature/t-1", str(tmp_path / "wt" / "db" / "t-1"))
    return repo


def _run(*args):
    a = parser.build_parser().parse_args(["gate", "run", *args])
    return a.f(a)


def _snapshot(tmp_path, repo):
    data = tmp_path / "data"
    return (
        (data / "state.json").read_bytes(),
        (data / "journal.jsonl").read_bytes(),
        _git(repo, "for-each-ref"),
    )


def test_req394_replay_of_ticket(ws, tmp_path, capsys):
    before = _snapshot(tmp_path, ws)
    assert _run("t-1", "--stage", "attempt") == 0
    assert capsys.readouterr().out.startswith("shell: pass in ")
    assert _snapshot(tmp_path, ws) == before


def _feature_branch(repo):
    _git(repo, "checkout", "-q", "-b", "feature/x")
    (repo / "b.txt").write_text("b\n")
    _git(repo, "add", "b.txt")
    _git(repo, "commit", "-qm", "b")
    _git(repo, "checkout", "-q", "main")


@pytest.mark.parametrize(
    ("command", "raises", "code"), [("true", False, 0), ("false", False, 1), ("true", True, None)]
)
def test_req394_branch_temporary_worktree(ws, cfg, monkeypatch, command, raises, code):
    _feature_branch(ws)
    cfg["test_command"] = command
    seen: list[tuple[str, str]] = []
    real = gates.replay_gate

    def spy(db, item, path, *args, **kw):
        seen.append((str(path), _git(path, "rev-parse", "--abbrev-ref", "HEAD")))
        if raises:
            raise RuntimeError("gate blew up")
        return real(db, item, path, *args, **kw)

    monkeypatch.setattr(gates, "replay_gate", spy)
    if raises:
        with pytest.raises(RuntimeError):
            _run("feature/x", "--stage", "base")
    else:
        assert _run("feature/x", "--stage", "base") == code
    (path, head) = seen[0]
    assert head == "HEAD"  # detached
    assert not Path(path).exists()
    assert path not in _git(ws, "worktree", "list")


def test_req394_comparison(ws, cfg, capsys):
    _use(cfg, {}, {"fake-local": {"outcome": "fail"}})
    rc = _run("t-1", "--stage", "attempt", "--backend", "shell", "--backend", "fake-local")
    lines = capsys.readouterr().out.splitlines()
    assert rc == 1
    assert lines[0].startswith("shell: pass in ")
    assert lines[1].startswith("fake-local: fail in ")
    assert lines[-1] == "backends differ"


def test_req394_remote_not_named(ws, cfg, fake, capsys):
    _feature_branch(ws)
    _use(cfg, {"base": ["shell", "fake-remote"]})
    assert _run("feature/x", "--stage", "base") == 0
    out = capsys.readouterr().out
    assert "fake-remote: skipped (remote, name it with --backend)" in out
    assert "shell: pass in " in out
    assert _calls(fake, "submit") == []


@pytest.mark.parametrize("dashed", ["target", "backend"])
def test_req394_dash_name_refused_before_git(ws, monkeypatch, capsys, dashed):
    def no_call(*a, **kw):
        raise AssertionError("no git or bd call before the refusal")

    monkeypatch.setattr("beads_orch.app.cli.checks.git", no_call)
    monkeypatch.setattr("beads_orch.app.cli.show.git", no_call)
    monkeypatch.setattr("beads_orch.app.cli.setup.git", no_call)
    monkeypatch.setattr("beads_orch.app.cli.checks.find_db", no_call)
    monkeypatch.setattr("beads_orch.app.cli.show.find_db", no_call)
    monkeypatch.setattr("beads_orch.app.cli.pipeline.find_db", no_call)
    monkeypatch.setattr("beads_orch.app.cli.control.find_db", no_call)
    monkeypatch.setattr("beads_orch.app.cli.approve.find_db", no_call)
    monkeypatch.setattr("beads_orch.app.cli.setup.find_db", no_call)
    monkeypatch.setattr("beads_orch.adapters.git.ops.sh", no_call)
    if dashed == "target":
        args = parser.build_parser().parse_args(["gate", "run", "--stage", "base", "--", "-x"])
    else:
        args = parser.build_parser().parse_args(
            ["gate", "run", "t-1", "--stage", "base", "--backend=-x"]
        )
    assert args.f(args) == 2
    assert "must not start with '-'" in capsys.readouterr().err


def test_req692_failing_gate_setup(repo, cfg, tmp_path, monkeypatch):
    """A gate stage whose `gate_setup` exits 1 fails as env with today's message."""
    from beads_orch.adapters import gate as gate_adapter

    monkeypatch.setattr(C, "tmp_root", tmp_path / "tmp", raising=False)
    (tmp_path / "tmp").mkdir()
    cfg["gate_setup"] = "echo setup-said-no; false"
    ok, why, kind, flaky = gate_adapter.execute(
        "db", "true", str(repo), stage="merge", changed=None, rerun=False
    )
    assert (ok, kind, flaky) == (False, "env", None)
    assert why == "gate setup failed (exit 1)\nsetup-said-no\n"
