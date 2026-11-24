"""Merge plumbing on offline temporary repositories, with every Git call recorded."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from beads_orch.adapters import git as adapters_git
from beads_orch.app import gitops
from tests.fakes.vcs import checkouts_of as _vcs_checkouts_of
from tests.fakes.vcs import merge_into as _vcs_merge_into
from tests.fakes.vcs import move_branch as _vcs_move_branch

pytestmark = pytest.mark.component("git")


def g(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo, name, text):
    (repo / name).write_text(text)
    g(repo, "add", name)
    g(repo, "commit", "-qm", name)
    return g(repo, "rev-parse", "HEAD")


class Recorder:
    def __init__(self, real):
        self.real = real
        self.calls = []
        self.message = "orch: merge feature/x"
        self.hook = lambda args, kw: None

    def __call__(self, *args, **kw):
        self.calls.append((args, Path(kw["cwd"])))
        result = self.hook(args, kw)
        return result if result is not None else self.real(*args, **kw)

    def commands(self, name):
        return [args for args, _ in self.calls if args[0] == name]


@pytest.fixture
def setup(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "develop")
    g(repo, "config", "user.name", "Test")
    g(repo, "config", "user.email", "test@example.com")
    g(repo, "config", "commit.gpgsign", "false")
    commit(repo, "tracked", "base\n")
    commit(repo, "staged", "base\n")
    old = g(repo, "rev-parse", "HEAD")
    g(repo, "checkout", "-qb", "feature/x")
    head = commit(repo, "added", "feature\n")
    g(repo, "checkout", "-qb", "docs/x", "develop")
    # Plumbing also works from the common Git directory, outside any working copy.
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo / ".git")
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo / ".git")
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo / ".git")
    monkeypatch.setattr(adapters_git, "repo_path", lambda db: repo / ".git")
    recorder = Recorder(gitops.git)
    monkeypatch.setattr("beads_orch.app.gitops.git", recorder)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", recorder)
    monkeypatch.setattr("beads_orch.app.gitops.git", recorder)
    monkeypatch.setattr(adapters_git, "git", recorder)
    yield repo, old, head, recorder
    for args, cwd in recorder.calls:
        assert not {"-f", "--force", "reset", "push", "checkout"}.intersection(args)
        if args[0] == "update-ref":
            assert len(args) == 6
            assert args[1:3] == ("-m", recorder.message)
            assert args[3] == "refs/heads/develop"
            assert all(re.fullmatch("[0-9a-f]{40}", oid) for oid in args[4:])
        if args[0] == "merge":
            assert args[1] == "--ff-only"
            assert cwd == repo or cwd == tmp_path / "target checkout"


def snapshot(repo):
    index = Path(g(repo, "rev-parse", "--git-path", "index"))
    if not index.is_absolute():
        index = repo / index
    return (
        g(repo, "symbolic-ref", "HEAD"),
        index.read_bytes(),
        {p.name: p.read_bytes() for p in repo.iterdir() if p.is_file() and p.name != ".git"},
    )


def test_other_dirty_checkout_untouched(setup):
    repo, old, head, rec = setup
    (repo / "tracked").write_text("dirty\n")
    (repo / "staged").write_text("staged\n")
    g(repo, "add", "staged")
    (repo / "untracked").write_text("untracked\n")
    before = snapshot(repo)
    assert _vcs_merge_into("db", "feature/x", "develop", allowed=lambda _b: True) == (
        True,
        "",
        "",
    )
    new = g(repo, "rev-parse", "develop")
    assert new not in (old, head)
    assert g(repo, "show", "-s", "--format=%P", new).split() == [old, head]
    assert g(repo, "rev-parse", new + "^{tree}") == g(repo, "rev-parse", head + "^{tree}")
    assert g(repo, "show", "-s", "--format=%B", new) == "Merge branch 'feature/x' into develop"
    assert snapshot(repo) == before
    assert all(cwd != repo or args[:2] == ("worktree", "list") for args, cwd in rec.calls)


def test_clean_target_fast_forwarded(setup):
    repo, old, head, rec = setup
    g(repo, "checkout", "-q", "develop")
    assert _vcs_merge_into("db", "feature/x", "develop", allowed=lambda _b: True) == (
        True,
        "",
        "",
    )
    new = g(repo, "rev-parse", "HEAD")
    assert g(repo, "show", "-s", "--format=%P", new).split() == [old, head]
    assert (repo / "added").read_text() == "feature\n"
    assert g(repo, "diff", head, "--") == ""
    assert g(repo, "status", "--porcelain") == ""
    assert not rec.commands("update-ref")
    assert rec.commands("merge") == [("merge", "--ff-only", new)]


def test_dirty_target_unchanged(setup):
    repo, old, _, rec = setup
    g(repo, "checkout", "-q", "develop")
    (repo / "tracked").write_text("dirty\n")
    before = snapshot(repo)
    ok, kind, why = _vcs_merge_into("db", "feature/x", "develop", allowed=lambda _b: True)
    assert (ok, kind) == (False, "checkout")
    assert why == f"{repo} has develop checked out with uncommitted changes."
    assert g(repo, "rev-parse", "develop") == old
    assert snapshot(repo) == before
    assert not rec.commands("merge") and not rec.commands("update-ref")


def test_dirty_linked_target_unchanged(setup, tmp_path):
    repo, old, _, rec = setup
    checkout = tmp_path / "target checkout"
    g(repo, "worktree", "add", str(checkout), "develop")
    (checkout / "tracked").write_text("dirty\n")
    before, main = snapshot(checkout), snapshot(repo)
    ok, kind, why = _vcs_merge_into("db", "feature/x", "develop", allowed=lambda _b: True)
    assert (ok, kind) == (False, "checkout")
    assert str(checkout) in why
    assert g(repo, "rev-parse", "develop") == old
    assert snapshot(checkout) == before and snapshot(repo) == main
    assert not rec.commands("merge") and not rec.commands("update-ref")


def test_prunable_target_checkout_holds_merge(setup, tmp_path):
    repo, old, _, rec = setup
    checkout = tmp_path / "deleted checkout"
    g(repo, "worktree", "add", str(checkout), "develop")
    shutil.rmtree(checkout)
    before = snapshot(repo)
    assert "prunable " in g(repo, "worktree", "list", "--porcelain")

    assert _vcs_merge_into("db", "feature/x", "develop", allowed=lambda _b: True) == (
        False,
        "checkout",
        f"{checkout} has develop checked out but does not exist; run git worktree prune.",
    )

    assert g(repo, "rev-parse", "develop") == old
    assert snapshot(repo) == before
    assert not rec.commands("status")
    assert not rec.commands("merge") and not rec.commands("update-ref")


def test_newline_worktree_path_cannot_inject_target(setup, tmp_path):
    repo, _, _, rec = setup
    checkout = tmp_path / "newline\nbranch refs/heads/develop\ncheckout"
    g(repo, "worktree", "add", "-b", "docs/newline", str(checkout), "develop")
    before = snapshot(checkout)

    assert _vcs_checkouts_of("db", "develop") == []
    assert _vcs_checkouts_of("db", "docs/newline") == [checkout]
    assert _vcs_merge_into("db", "feature/x", "develop", allowed=lambda _b: True) == (
        True,
        "",
        "",
    )

    assert snapshot(checkout) == before
    assert len(rec.commands("update-ref")) == 1
    assert not rec.commands("status") and not rec.commands("merge")
    assert all(cwd != checkout for _, cwd in rec.calls)


def test_untracked_collision_refuses_fast_forward(setup):
    repo, old, _, rec = setup
    g(repo, "checkout", "-q", "develop")
    (repo / "added").write_text("keep me\n")
    before = snapshot(repo)
    ok, kind, why = _vcs_merge_into("db", "feature/x", "develop", allowed=lambda _b: True)
    assert (ok, kind) == (False, "checkout")
    assert why.startswith(f"Fast-forward of {repo} to the merge failed:")
    assert g(repo, "rev-parse", "develop") == old
    assert snapshot(repo) == before
    assert len(rec.commands("merge")) == 1


def test_concurrent_update_preserved(setup):
    repo, old, _, rec = setup
    tree = g(repo, "rev-parse", old + "^{tree}")
    concurrent = g(repo, "commit-tree", tree, "-p", old, "-m", "concurrent")

    def inject(args, kw):
        if args[0] == "update-ref":
            g(repo, "update-ref", "refs/heads/develop", concurrent, old)

    rec.hook = inject
    ok, kind, why = _vcs_merge_into("db", "feature/x", "develop", allowed=lambda _b: True)
    assert (ok, kind) == (False, "conflict")
    assert why.startswith("target moved:")
    assert g(repo, "rev-parse", "develop") == concurrent
    assert len(rec.commands("update-ref")) == 1


def test_target_not_ancestor(setup):
    repo, _, _, rec = setup
    g(repo, "checkout", "-q", "develop")
    old = commit(repo, "new-base", "advanced\n")
    ok, kind, why = _vcs_merge_into("db", "feature/x", "develop", allowed=lambda _b: True)
    assert (ok, kind) == (False, "conflict")
    assert why == f"target moved: develop is at {old[:12]}, which feature/x does not contain"
    assert not rec.commands("commit-tree")


@pytest.mark.parametrize(
    "branch,target,missing", [("missing", "develop", "missing"), ("feature/x", "absent", "absent")]
)
def test_missing_ref(setup, branch, target, missing):
    _, _, _, rec = setup
    assert _vcs_merge_into("db", branch, target, allowed=lambda _b: True) == (
        False,
        "env",
        f"Branch {missing} not found in db.",
    )
    assert not rec.commands("commit-tree")


def failure(args, text="failure"):
    return subprocess.CompletedProcess(args, 1, "", text)


def test_commit_tree_failure(setup):
    _, _, _, rec = setup
    rec.hook = lambda args, kw: failure(args, "x" * 400) if args[0] == "commit-tree" else None
    assert _vcs_merge_into("db", "feature/x", "develop", allowed=lambda _b: True) == (
        False,
        "env",
        "git commit-tree failed: " + "x" * 300,
    )
    assert not rec.commands("update-ref")


def test_worktree_list_failure(setup):
    _, _, _, rec = setup
    rec.hook = lambda args, kw: failure(args, "x" * 400) if args[0] == "worktree" else None
    assert _vcs_merge_into("db", "feature/x", "develop", allowed=lambda _b: True) == (
        False,
        "env",
        "git worktree list failed: " + "x" * 300,
    )
    assert not rec.commands("update-ref") and not rec.commands("merge")


def test_checkouts_parse_porcelain(setup):
    _, _, _, rec = setup
    sample = """worktree /bare
bare
branch refs/heads/develop

worktree /detached
HEAD abc
detached
branch refs/heads/develop

worktree /locked path
HEAD abc
branch refs/heads/develop
locked reason

worktree /other
HEAD abc
branch refs/heads/docs/x

worktree /matching
HEAD abc
branch refs/heads/develop

""".replace("\n", "\0")
    rec.hook = lambda args, kw: subprocess.CompletedProcess(args, 0, sample, "")
    assert _vcs_checkouts_of("db", "develop") == [Path("/locked path"), Path("/matching")]
    assert rec.calls[0][0] == ("worktree", "list", "--porcelain", "-z")


def test_multiple_checkouts_refused(setup):
    repo, old, _, rec = setup
    sample = "".join(f"worktree /{n}\0branch refs/heads/develop\0\0" for n in ("one", "two"))
    rec.hook = lambda args, kw: (
        subprocess.CompletedProcess(args, 0, sample, "") if args[0] == "worktree" else None
    )
    assert _vcs_merge_into("db", "feature/x", "develop", allowed=lambda _b: True) == (
        False,
        "checkout",
        "develop is checked out in more than one working copy: /one, /two.",
    )
    assert g(repo, "rev-parse", "develop") == old
    assert not rec.commands("merge") and not rec.commands("update-ref")


@pytest.mark.parametrize("failed", [False, True])
def test_target_changed_after_fast_forward(setup, failed):
    repo, old, _, rec = setup
    g(repo, "checkout", "-q", "develop")

    def inject(args, kw):
        if args == ("rev-parse", "refs/heads/develop"):
            return failure(args) if failed else subprocess.CompletedProcess(args, 0, old, "")

    rec.hook = inject
    ok, kind, why = _vcs_merge_into("db", "feature/x", "develop", allowed=lambda _b: True)
    assert (ok, kind) == (False, "conflict")
    assert why.startswith("target moved:")
    assert len(rec.commands("merge")) == 1


def test_status_failure_does_not_merge(setup):
    repo, old, _, rec = setup
    g(repo, "checkout", "-q", "develop")
    rec.hook = lambda args, kw: failure(args) if args[0] == "status" else None
    assert _vcs_merge_into("db", "feature/x", "develop", allowed=lambda _b: True) == (
        False,
        "env",
        "git status failed: failure",
    )
    assert g(repo, "rev-parse", "develop") == old
    assert not rec.commands("merge")


def test_move_branch_custom_message(setup):
    repo, old, head, rec = setup
    rec.message = "orch: sync integration"
    assert _vcs_move_branch(
        "db", "develop", head, old, allowed=lambda _b: True, msg=rec.message
    ) == (True, "", "")
    assert g(repo, "rev-parse", "develop") == head
    assert rec.commands("update-ref")[0][2] == rec.message


def test_main_repo_path(setup, monkeypatch):
    repo, _, _, rec = setup
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr(adapters_git, "repo_path", lambda db: repo)
    before = snapshot(repo)
    assert _vcs_merge_into("db", "feature/x", "develop", allowed=lambda _b: True) == (
        True,
        "",
        "",
    )
    assert snapshot(repo) == before
    assert all(cwd in (repo, repo / ".git") for _, cwd in rec.calls)
    assert all(cwd == repo / ".git" for args, cwd in rec.calls if args[:2] != ("worktree", "list"))


def test_trailer_follows_one_blank_line(setup):
    repo, _, _, _ = setup
    assert _vcs_merge_into(
        "db",
        "feature/x",
        "develop",
        allowed=lambda _b: True,
        trailers=("Reviewed-by: R <r@example.com>",),
    ) == (True, "", "")
    body = g(repo, "log", "-1", "--format=%B", "develop")
    assert body == "Merge branch 'feature/x' into develop\n\nReviewed-by: R <r@example.com>"


def test_malformed_trailer_dropped(setup, monkeypatch):
    repo, old, _, rec = setup
    lines = []
    monkeypatch.setattr("beads_orch.app.gitops.log", lines.append)
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", lines.append)
    monkeypatch.setattr("beads_orch.app.gitops.log", lines.append)
    monkeypatch.setattr(adapters_git, "log", lines.append)
    assert _vcs_merge_into(
        "db", "feature/x", "develop", allowed=lambda _b: True, trailers=("a\nb",)
    ) == (True, "", "")
    assert g(repo, "log", "-1", "--format=%B", "develop") == (
        "Merge branch 'feature/x' into develop"
    )
    assert lines == ["feature/x: dropped a malformed merge trailer"]
    assert len(rec.commands("update-ref")) == 1
    assert rec.commands("update-ref")[0][4:] == (g(repo, "rev-parse", "develop"), old)


def test_merge_into_refuses_a_branch_that_is_not_allowed(setup):
    repo, old, head, rec = setup
    before = g(repo, "rev-parse", "develop")
    ok, kind, _why = _vcs_merge_into("db", "feature/x", "develop", allowed=lambda b: b == "other")
    assert (ok, kind) == (False, "refused")
    assert g(repo, "rev-parse", "develop") == before
    assert not rec.commands("update-ref")
    ok, kind, _why = _vcs_move_branch("db", "develop", head, old, allowed=lambda _b: False)
    assert (ok, kind) == (False, "refused")
    assert g(repo, "rev-parse", "develop") == before
