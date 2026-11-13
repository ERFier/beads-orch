"""A passed release gate resets the base gate count by the commit it tested (REQ-749)."""

from __future__ import annotations

import subprocess
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from beads_orch.adapters import git as adapters_git
from beads_orch.app import basegate
from beads_orch.app import gate as gates
from beads_orch.app.pipeline import release
from beads_orch.platform.config import C
from beads_orch.store.runs import PipelineRunRecord
from beads_orch.store.state import load_state


def g(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo, name):
    (repo / name).write_text(name)
    g(repo, "add", name)
    g(repo, "commit", "-qm", name)
    return g(repo, "rev-parse", "HEAD")


class Stop(Exception):
    pass


@pytest.fixture
def rel(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "develop")
    g(repo, "config", "user.name", "T")
    g(repo, "config", "user.email", "t@example.com")
    g(repo, "config", "commit.gpgsign", "false")
    e = SimpleNamespace(repo=repo, logs=[], gate=[(True, "", "")], wt=None)
    e.base = commit(repo, "base")
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "data" / "state.json", raising=False)
    monkeypatch.setattr(C, "general", {"journal": False}, raising=False)
    monkeypatch.setattr(
        C,
        "repos",
        {"db": {"standalone_test_command": "true", "test_command": "true"}},
        raising=False,
    )
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr(adapters_git, "repo_path", lambda db: repo)
    monkeypatch.setattr(basegate, "base_of", lambda db: "develop")
    monkeypatch.setattr(release, "log", e.logs.append)
    monkeypatch.setattr(release, "notify_event", lambda *a, **k: None)
    monkeypatch.setattr(gates, "test_cmd", lambda *a, **k: "true")

    @contextmanager
    def worktree(*a, **k):
        yield e.wt or repo

    def stop(*a, **k):
        raise Stop

    monkeypatch.setattr(release, "release_worktree", worktree)
    monkeypatch.setattr(gates, "release_gate", lambda *a, **k: e.gate[0])
    monkeypatch.setattr(release, "run_command", stop)  # the step ends after the gate
    e.monkeypatch = monkeypatch
    return e


def counted(*pairs):
    basegate._atomic(lambda d: [basegate.count(d, "db", t, c) for t, c in pairs] and None)


def start(e):
    ctx = SimpleNamespace(
        record=PipelineRunRecord(db="db", commit=e.base, change="x"),
        db="db",
        arg="",
        step="x",
        cfg={},
    )
    with pytest.raises(Stop):
        release._release_commit(ctx, {"version": "1.0.0", "branch": "release/1.0.0"}, ".", "f")


def since():
    e = load_state()["base_gate"]["db"]
    return e["since"], e["count"]


@pytest.mark.req("REQ-749")
def test_req749_a_merge_after_the_recorded_release_commit_stays_counted(rel):
    # the gate tests the release worktree HEAD: earlier merges are covered, the later one is not
    m1 = commit(rel.repo, "m1")
    g(rel.repo, "branch", "rc", "HEAD")
    m2 = commit(rel.repo, "m2")
    counted(("t1", m1), ("t2", m1), ("t3", m2))
    g(rel.repo, "checkout", "-q", "--detach", "rc")
    rel.wt = rel.repo  # the worktree is at the release commit
    start(rel)
    assert since() == (["t3"], 1)


@pytest.mark.req("REQ-749")
def test_req749_a_reused_release_worktree_resets_by_its_head(rel, tmp_path):
    m1 = commit(rel.repo, "m1")
    counted(("t1", m1))
    m2 = commit(rel.repo, "m2")
    counted(("t2", m2))
    wt = tmp_path / "wt"
    g(rel.repo, "worktree", "add", "-q", "--detach", str(wt), m1)
    rel.wt = wt  # reused, sitting at m1 though rec.commit is the older base
    start(rel)
    assert since() == (["t2"], 1)


@pytest.mark.req("REQ-749")
def test_req749_a_failing_release_gate_resets_nothing(rel):
    counted(("t1", commit(rel.repo, "m1")))
    rel.gate[0] = (False, "failed", "out")
    ctx = SimpleNamespace(
        record=PipelineRunRecord(db="db", commit=rel.base, change="x"),
        db="db",
        arg="",
        step="x",
        cfg={},
    )
    out = release._release_commit(ctx, {"version": "1.0.0", "branch": "release/1.0.0"}, ".", "f")
    assert out is not None and since() == (["t1"], 1)


@pytest.mark.req("REQ-749")
def test_req749_a_reset_error_is_logged_and_the_release_goes_on(rel):
    counted(("t1", commit(rel.repo, "m1")))

    def boom(db, gated, **kw):
        raise RuntimeError("no state")

    rel.monkeypatch.setattr(basegate, "reset_covered_saved", boom)
    start(rel)  # reached run_command: the release went on
    assert any("base gate count not reset: RuntimeError" in x for x in rel.logs)
