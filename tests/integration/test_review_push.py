"""REQ-463: `gitops.push_review_branch` against a temporary repo and a bare remote."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.adapters.git import ops

pytestmark = pytest.mark.component("git")


def g(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo: Path, name: str) -> str:
    (repo / name).write_text(name)
    g(repo, "add", name)
    g(repo, "commit", "-qm", name)
    return g(repo, "rev-parse", "HEAD")


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo, remote = tmp_path / "repo", tmp_path / "remote.git"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "develop")
    for k, v in (("user.name", "T"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
        g(repo, "config", k, v)
    commit(repo, "base")
    g(tmp_path, "init", "-q", "--bare", "-b", "develop", str(remote))
    g(repo, "remote", "add", "origin", str(remote))
    g(repo, "push", "-q", "origin", "develop")
    cfg = SimpleNamespace(
        repos={"db": {"base_branch": "develop"}},
        general={"branch_prefixes": {"task": "feature"}},
        pipelines={},
    )
    monkeypatch.setattr("beads_orch.app.gitops.C", cfg)
    monkeypatch.setattr("beads_orch.adapters.git.ops.C", cfg)
    monkeypatch.setattr("beads_orch.app.gitops.C", cfg)
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda msg: None)
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", lambda msg: None)
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda msg: None)
    monkeypatch.setattr(
        "beads_orch.app.reviewreq.settings", lambda db, cfg=None: {"remote": "origin"}
    )
    monkeypatch.setattr(
        "beads_orch.adapters.reviewreq.settings", lambda db, cfg=None: {"remote": "origin"}
    )
    g(repo, "checkout", "-qb", "feature/x-1")
    tip = commit(repo, "work")
    return SimpleNamespace(repo=repo, remote=remote, tip=tip)


def refs(remote: Path) -> dict[str, str]:
    out = g(remote, "for-each-ref", "--format=%(objectname) %(refname)")
    return {ln.split(" ", 1)[1]: ln.split(" ", 1)[0] for ln in out.splitlines()}


def changed(before: dict, after: dict) -> set[str]:
    return {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}


def test_req463_ticket_branch_pushed(env):
    g(env.repo, "tag", "local-tag", env.tip)
    before = refs(env.remote)
    assert ops.push_review_branch("db", "feature/x-1", env.tip) == ops.PushResult(True, None)
    after = refs(env.remote)
    assert changed(before, after) == {"refs/heads/feature/x-1"}
    assert after["refs/heads/feature/x-1"] == env.tip
    assert "refs/tags/local-tag" not in after
    # pushing the same tip again is a no-op success
    assert ops.push_review_branch("db", "feature/x-1", env.tip).ok


def test_req463_unpublished_base_commits(env):
    g(env.repo, "checkout", "-q", "develop")
    commit(env.repo, "unpublished")  # base moved locally, not on the remote
    g(env.repo, "checkout", "-qb", "feature/y-1")
    tip = commit(env.repo, "y")
    before = refs(env.remote)
    assert ops.push_review_branch("db", "feature/y-1", tip) == ops.PushResult(
        False, "base not published"
    )
    assert refs(env.remote) == before


def test_req463_diverged_remote_branch(env):
    assert ops.push_review_branch("db", "feature/x-1", env.tip).ok
    g(env.repo, "reset", "-q", "--hard", "HEAD~1")
    other = commit(env.repo, "rewritten")
    before = refs(env.remote)
    assert ops.push_review_branch("db", "feature/x-1", other) == ops.PushResult(
        False, "review branch diverged"
    )
    assert refs(env.remote) == before


@pytest.mark.parametrize("branch", ["develop", "main", "unprefixed"])
def test_req463_base_branch_refused(env, branch):
    before = refs(env.remote)
    assert ops.push_review_branch("db", branch, env.tip) == ops.PushResult(False, "branch refused")
    assert refs(env.remote) == before


def test_req463_remote_base_unknown(env):
    g(env.remote, "branch", "-m", "develop", "other")
    before = refs(env.remote)
    assert ops.push_review_branch("db", "feature/x-1", env.tip) == ops.PushResult(
        False, "remote base unknown"
    )
    assert refs(env.remote) == before
