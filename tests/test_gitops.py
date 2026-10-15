"""sync_with_base, ensure_base, unmerged_paths and paths_text on temporary git repos."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beads_orch import gitops


def g(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)


def commit(repo: Path, name: str, text: str, msg: str = "c") -> None:
    (repo / name).write_text(text)
    g(repo, "add", name)
    r = g(repo, "commit", "-q", "-m", msg)
    assert r.returncode == 0, r.stderr


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = tmp_path / "repo"
    r.mkdir()
    g(r, "init", "-q", "-b", "develop")
    g(r, "config", "user.email", "t@example.com")
    g(r, "config", "user.name", "T")
    g(r, "config", "commit.gpgsign", "false")
    commit(r, "README.md", "one\n", "init")
    g(r, "checkout", "-q", "-b", "feature/x")
    monkeypatch.setattr(gitops, "base_of", lambda db: "develop")
    return r


def advance_develop(repo: Path, name: str, text: str) -> None:
    g(repo, "checkout", "-q", "develop")
    commit(repo, name, text, "develop change")
    g(repo, "checkout", "-q", "feature/x")


def conflict_setup(repo: Path) -> None:
    commit(repo, "README.md", "feature\n", "feature change")
    advance_develop(repo, "README.md", "develop\n")


def has_merge_head(repo: Path) -> bool:
    return g(repo, "rev-parse", "-q", "--verify", "MERGE_HEAD").returncode == 0


def is_ancestor(repo: Path, rev: str = "develop") -> bool:
    return g(repo, "merge-base", "--is-ancestor", rev, "HEAD").returncode == 0


def test_sync_leave_conflict(repo):
    conflict_setup(repo)
    assert gitops.sync_with_base("db", str(repo), leave_conflict=True) == "conflict"
    assert has_merge_head(repo)
    assert gitops.unmerged_paths(str(repo)) == ["README.md"]


def test_sync_conflict_aborts_by_default(repo):
    conflict_setup(repo)
    assert gitops.sync_with_base("db", str(repo)) is False
    assert not has_merge_head(repo)
    assert g(repo, "status", "--porcelain").stdout == ""


def test_sync_merges_clean(repo):
    commit(repo, "a.txt", "a\n")
    advance_develop(repo, "b.txt", "b\n")
    assert gitops.sync_with_base("db", str(repo)) is True
    assert is_ancestor(repo)


def test_sync_dirty_worktree_does_nothing(repo):
    advance_develop(repo, "b.txt", "b\n")
    (repo / "README.md").write_text("dirty\n")
    assert gitops.sync_with_base("db", str(repo)) is True
    assert not is_ancestor(repo)


def test_unmerged_paths_failure(tmp_path):
    assert gitops.unmerged_paths(str(tmp_path)) == []


def test_ensure_base_ok(repo):
    assert gitops.ensure_base("db", str(repo)) == ("ok", [])


def test_ensure_base_merged(repo):
    advance_develop(repo, "b.txt", "b\n")
    assert gitops.ensure_base("db", str(repo)) == ("merged", [])
    assert is_ancestor(repo)


def test_ensure_base_conflict(repo):
    conflict_setup(repo)
    assert gitops.ensure_base("db", str(repo)) == ("conflict", ["README.md"])
    assert not has_merge_head(repo)
    assert g(repo, "status", "--porcelain").stdout == ""


def test_ensure_base_failed_merge_without_paths(repo, monkeypatch):
    monkeypatch.setattr(gitops, "base_of", lambda db: "nope")
    calls: list[tuple] = []
    real = gitops.git

    def spy(*args, **kw):
        calls.append(args)
        return real(*args, **kw)

    monkeypatch.setattr(gitops, "git", spy)
    assert gitops.ensure_base("db", str(repo)) == ("conflict", [])
    assert ("merge", "--abort") not in calls


def test_ensure_base_is_ancestor_error_leads_to_merge(repo, monkeypatch):
    real = gitops.git
    seen: list[tuple] = []

    def fake(*args, **kw):
        seen.append(args)
        if args[:2] == ("merge-base", "--is-ancestor"):
            return subprocess.CompletedProcess(args, 128, "", "boom")
        return real(*args, **kw)

    monkeypatch.setattr(gitops, "git", fake)
    result = gitops.ensure_base("db", str(repo))
    assert result[0] != "ok"
    assert any(a[:1] == ("merge",) for a in seen)


def test_ensure_base_uses_branch_not_tag(repo):
    g(repo, "checkout", "-q", "--orphan", "other")
    commit(repo, "o.txt", "o\n", "unrelated")
    g(repo, "tag", "develop")
    g(repo, "checkout", "-q", "feature/x")
    advance_develop(repo, "b.txt", "b\n")
    assert gitops.ensure_base("db", str(repo)) == ("merged", [])
    assert is_ancestor(repo, "refs/heads/develop")
    assert not is_ancestor(repo, "refs/tags/develop")


def test_paths_text():
    assert gitops.paths_text([]) == "(no paths reported)"
    assert gitops.paths_text(["a", "b", "c"]) == "a, b, c"
    names = [f"f{i}" for i in range(30)]
    assert gitops.paths_text(names) == ", ".join(names[:20]) + " (+10 more)"


def start_conflict(repo: Path) -> None:
    conflict_setup(repo)
    assert gitops.sync_with_base("db", str(repo), leave_conflict=True) == "conflict"


def parents(repo: Path) -> list[str]:
    return g(repo, "log", "-1", "--format=%P").stdout.split()


def test_unresolved_merge_conflict_in_progress(repo):
    start_conflict(repo)
    assert gitops.unresolved_merge(str(repo)) == ["README.md"]


def test_unresolved_merge_staged_with_markers(repo):
    start_conflict(repo)
    g(repo, "add", "README.md")
    assert gitops.unresolved_merge(str(repo)) == ["README.md"]


def test_commit_all_concludes_merge_resolved_to_ours(repo):
    start_conflict(repo)
    (repo / "README.md").write_text("feature\n")
    g(repo, "add", "README.md")
    assert gitops.unresolved_merge(str(repo)) == []
    gitops.commit_all(str(repo), "merge", "body")
    assert len(parents(repo)) == 2
    assert not has_merge_head(repo)


def test_commit_all_concludes_merge_with_changes(repo):
    start_conflict(repo)
    (repo / "README.md").write_text("both\n")
    g(repo, "add", "README.md")
    assert gitops.unresolved_merge(str(repo)) == []
    gitops.commit_all(str(repo), "merge", "body")
    assert len(parents(repo)) == 2


def test_unresolved_merge_whitespace_only(repo):
    (repo / "a.py").write_text("x = 1 \n")
    g(repo, "add", "a.py")
    assert gitops.unresolved_merge(str(repo)) == []


def test_unresolved_merge_check_raises(repo, monkeypatch):
    start_conflict(repo)
    real = gitops.git

    def fake(*args, **kw):
        if args[:2] == ("diff", "--check"):
            raise OSError("boom")
        return real(*args, **kw)

    monkeypatch.setattr(gitops, "git", fake)
    assert gitops.unresolved_merge(str(repo)) == ["README.md"]


def test_commit_all_nothing_staged_no_merge(repo):
    before = g(repo, "rev-parse", "HEAD").stdout
    gitops.commit_all(str(repo), "s", "b")
    assert g(repo, "rev-parse", "HEAD").stdout == before
