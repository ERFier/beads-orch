"""REQ-153 (a) guard part, (c): release_movable, tag_exists and create_tag on a temporary repo."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beads_orch.adapters import git as adapters_git
from beads_orch.adapters.git import ops
from beads_orch.app import gate as gates
from beads_orch.app import gitops
from beads_orch.platform.config import C

pytestmark = pytest.mark.component("git")

DB = "app"
SHA = "a" * 40


def g(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = tmp_path / "repo"
    r.mkdir()
    g(r, "init", "-q", "-b", "develop")
    g(r, "config", "user.email", "t@example.com")
    g(r, "config", "user.name", "T")
    g(r, "config", "commit.gpgsign", "false")
    (r / "README.md").write_text("one\n")
    g(r, "add", ".")
    assert g(r, "commit", "-q", "-m", "init").returncode == 0
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: r)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: r)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: r)
    monkeypatch.setattr(adapters_git, "repo_path", lambda db: r)
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr(
        C, "pipelines", {DB: {"steps": ["a", "release"], "release_branch": "main"}}, raising=False
    )
    return r


def head(repo: Path) -> str:
    return g(repo, "rev-parse", "HEAD").stdout.strip()


@pytest.fixture
def calls(monkeypatch):
    log: list[tuple] = []
    real = gitops.git

    def spy(*args, **kw):
        log.append(args)
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", spy)
    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    monkeypatch.setattr(adapters_git, "git", spy)
    return log


@pytest.mark.req("REQ-153")
def test_release_movable_only_for_release_branch_with_step(repo, monkeypatch):
    assert gitops.release_movable(DB, "main") is True
    assert gitops.release_movable(DB, "develop") is False
    assert gitops.release_movable(DB, "other") is False
    assert gitops.release_movable(DB, "") is False
    assert gitops.release_movable("nope", "main") is False
    monkeypatch.setitem(C.pipelines[DB], "steps", ["a"])
    assert gitops.release_movable(DB, "main") is False
    monkeypatch.setitem(C.pipelines[DB], "steps", ["release"])
    monkeypatch.setitem(C.pipelines[DB], "release_branch", "develop")
    assert gitops.release_movable(DB, "develop") is False


@pytest.mark.req("REQ-153")
def test_release_movable_for_release_table_only_repo(repo, monkeypatch):
    monkeypatch.setattr(C, "pipelines", {}, raising=False)
    monkeypatch.setattr(
        C, "releases", {DB: {"steps": ["release"], "release_branch": "stable"}}, raising=False
    )
    assert gitops.release_movable(DB, "stable") is True
    assert gitops.release_movable(DB, "develop") is False
    assert gitops.release_movable(DB, "other") is False
    assert gitops.release_movable(DB, "") is False
    assert gitops.release_movable("nope", "stable") is False
    monkeypatch.setitem(C.releases[DB], "release_branch", "develop")
    assert gitops.release_movable(DB, "develop") is False


@pytest.mark.req("REQ-153")
def test_movable_and_do_merge_still_refuse_release_branch(repo, monkeypatch):
    s = {"specs": {}}
    assert gitops.movable(DB, "main", s) is False
    assert gitops.movable(DB, "develop", s) is True
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {})
    monkeypatch.setattr(gitops, "change_epic", lambda db, tid, s: None)
    with pytest.raises(ValueError, match="not a branch orch may move"):
        gitops.do_merge(DB, "x-1", s, target="main")


@pytest.mark.req("REQ-153")
def test_create_tag_makes_annotated_tag_on_commit(repo, calls):
    first = head(repo)
    (repo / "b").write_text("b\n")
    g(repo, "add", "b")
    g(repo, "commit", "-q", "-m", "two")
    assert not ops.tag_exists(DB, "v0.17.0")
    ops.create_tag(DB, "v0.17.0", "app 0.17.0", first)
    assert ops.tag_exists(DB, "v0.17.0")
    assert g(repo, "cat-file", "-t", "v0.17.0").stdout.strip() == "tag"
    assert g(repo, "rev-parse", "v0.17.0^{commit}").stdout.strip() == first
    assert "app 0.17.0" in g(repo, "tag", "-n1", "v0.17.0").stdout
    verbs = {a[0] for a in calls}
    assert not verbs & {"push", "fetch", "pull", "ls-remote", "remote"}
    assert all("-f" not in a and "--force" not in a for a in calls)


@pytest.mark.req("REQ-153")
def test_create_tag_existing_tag_raises_and_stays(repo):
    first = head(repo)
    ops.create_tag(DB, "v0.17.0", "m", first)
    oid = g(repo, "rev-parse", "v0.17.0").stdout
    (repo / "b").write_text("b\n")
    g(repo, "add", "b")
    g(repo, "commit", "-q", "-m", "two")
    with pytest.raises(RuntimeError, match="tag v0.17.0 exists; the existing tag is unchanged"):
        ops.create_tag(DB, "v0.17.0", "other", head(repo))
    assert g(repo, "rev-parse", "v0.17.0").stdout == oid


@pytest.mark.req("REQ-153")
@pytest.mark.parametrize("tag", ["0.17.0", "v1.2", "v1.2.3-rc1", "-fv1.2.3", "v1.2.3\n", ""])
def test_create_tag_bad_name_raises_before_git(repo, calls, tag):
    with pytest.raises(ValueError):
        ops.create_tag(DB, tag, "m", head(repo))
    assert calls == []


@pytest.mark.req("REQ-153")
@pytest.mark.parametrize("commit", ["HEAD", "abc", "g" * 40, "A" * 40, "a" * 41, ""])
def test_create_tag_bad_commit_raises_before_git(repo, calls, commit):
    with pytest.raises(ValueError):
        ops.create_tag(DB, "v0.17.0", "m", commit)
    assert calls == []


@pytest.mark.req("REQ-153")
def test_create_tag_git_failure_raises_runtime_error(repo):
    with pytest.raises(RuntimeError, match="git tag v0.17.0 failed"):
        ops.create_tag(DB, "v0.17.0", "m", SHA)
    assert not ops.tag_exists(DB, "v0.17.0")


@pytest.mark.parametrize("rerun_ok", [True, False])
def test_release_gate_reruns_and_journals_like_run_gate(repo, monkeypatch, tmp_path, rerun_ok):
    lines: list[dict] = []
    monkeypatch.setattr(gates, "journal_gate", lambda **f: lines.append(f))
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "emit", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "notify_event", lambda *a, **k: None)
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {"journal": False}, raising=False)
    monkeypatch.setattr(C, "wt_root", tmp_path / "wt", raising=False)
    gate = {"test_command": "exit 1", "gate_rerun": "true" if rerun_ok else "exit 1"}
    monkeypatch.setattr(C, "repos", {DB: gate}, raising=False)
    ok, _why, _ = gates.release_gate(DB, repo, "release-1.0")
    assert ok is rerun_ok
    first, second = lines
    assert (first["stage"], first["rerun_of"], first["scope"]) == ("release", None, "full")
    assert (second["stage"], second["rerun_of"]) == ("rerun", "release")
    assert second["flaky"] is rerun_ok
