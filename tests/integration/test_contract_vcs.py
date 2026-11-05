"""One Vcs contract for real offline Git and the in-memory implementation."""

from __future__ import annotations

import inspect
import subprocess

import pytest

from beads_orch.adapters import git as adapters_git
from beads_orch.adapters.git import GitVcs
from beads_orch.ports.vcs import Vcs, VcsError
from tests.fakes.vcs import MemoryVcs


def g(root, *args):
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.fixture(params=["git", "memory"])
def repo(request, tmp_path, monkeypatch):
    root = tmp_path / "repo"
    if request.param == "git":
        root.mkdir()
        g(root, "init", "-qb", "human")
        g(root, "config", "user.name", "Test")
        g(root, "config", "user.email", "test@example.com")
        g(root, "config", "commit.gpgsign", "false")
        (root / "tracked").write_text("base")
        g(root, "add", ".")
        g(root, "commit", "-qm", "base")
        old = g(root, "rev-parse", "HEAD")
        g(root, "branch", "target")
        (root / "tracked").write_text("source")
        g(root, "commit", "-qam", "source")
        head = g(root, "rev-parse", "HEAD")
        g(root, "branch", "source")
        monkeypatch.setattr(adapters_git, "repo_path", lambda db: root)
        port = GitVcs("db")
    else:
        port = MemoryVcs(root)
        old = port.commit()
        head = port.commit(old)
        port.refs.update({"refs/heads/target": old, "refs/heads/source": head})
    return port, root, old, head


def test_req595_create_only_ref(repo):
    port, _, old, head = repo
    assert not port.update_ref("refs/heads/target", head, None)
    assert port.resolve("target") == old


def test_req595_target_moved(repo):
    port, _, old, head = repo
    assert port.update_ref("refs/heads/target", head, old)
    assert port.update_ref("refs/heads/source", old, head)
    out = port.merge_into("source", "target", allowed=lambda _: True)
    assert not out.ok and out.kind == "conflict" and out.commit is None
    assert out.why == f"target moved: target is at {head[:12]}, which source does not contain"
    assert port.resolve("target") == head


def test_req595_target_not_allowed(repo):
    port, _, old, head = repo
    for out in (
        port.merge_into("source", "target", allowed=lambda _: False),
        port.move_branch("target", head, old, allowed=lambda _: False),
    ):
        assert not out.ok and out.kind == "refused"
        assert out.why == "target is not a branch orch may move in db."
        assert port.resolve("target") == old


@pytest.mark.parametrize("checkouts", [0, 1, "dirty", 2])
def test_move_mechanics(repo, checkouts):
    port, root, old, head = repo
    paths = [root.parent / "one", root.parent / "two"]
    count = 1 if checkouts == "dirty" else checkouts
    for path in paths[:count]:
        if isinstance(port, MemoryVcs):
            port.checkout_map[path] = "target", checkouts == "dirty"
        else:
            g(root, "worktree", "add", "--force", str(path), "target")
            if checkouts == "dirty":
                (path / "tracked").write_text("dirty")
    assert port.checkouts("target") == tuple(paths[:count])
    out = port.move_branch("target", head, old, allowed=lambda _: True, message="orch: move")
    if checkouts == "dirty":
        assert (out.ok, out.kind, out.why) == (
            False,
            "checkout",
            f"{paths[0]} has target checked out with uncommitted changes.",
        )
    elif checkouts == 2:
        assert (out.ok, out.kind, out.why) == (
            False,
            "checkout",
            f"target is checked out in more than one working copy: {paths[0]}, {paths[1]}.",
        )
    else:
        assert (out.ok, out.kind, out.why) == (True, "", "")
        assert port.resolve("target") == head
        if count:
            assert port.resolve("HEAD", at=paths[0]) == head
    if not out.ok:
        assert port.resolve("target") == old


def test_merge_commit(repo):
    port, _, old, head = repo
    out = port.merge_into("source", "target", allowed=lambda _: True)
    assert (out.ok, out.kind, out.why) == (True, "", "")
    assert out.commit == port.resolve("target") and out.commit not in (old, head)
    assert port.is_ancestor(old, out.commit) and port.is_ancestor(head, out.commit)


def test_resolve_and_ancestry(repo):
    port, _, old, head = repo
    assert port.resolve("absent") is None
    assert port.resolve("source") == head
    assert port.is_ancestor(old, head)
    assert not port.is_ancestor(head, old)


def test_worktree_reuse_create(repo):
    port, root, old, _ = repo
    path = root.parent / "worktree"
    assert port.worktree(path, "new", "target") == path
    assert port.resolve("new") == old
    assert port.resolve("HEAD", at=path) == old
    assert port.worktree(path, "ignored", "absent") == path
    assert port.resolve("ignored") is None
    existing = root.parent / "existing"
    assert port.worktree(existing, "target", "absent") == existing
    assert port.resolve("HEAD", at=existing) == old


def test_ref_cas_delete(repo):
    port, _, old, head = repo
    assert port.update_ref("refs/heads/new", old, None)
    assert not port.update_ref("refs/heads/new", old, head)
    assert port.resolve("new") == old
    assert port.update_ref("refs/heads/new", head, old, "orch: update")
    assert port.resolve("new") == head
    port.delete_ref("refs/heads/new")
    assert port.resolve("new") is None
    port.delete_ref("refs/heads/new")


def test_unreadable_registry(repo, monkeypatch):
    port, _, _, _ = repo
    if isinstance(port, MemoryVcs):
        return  # Only Git has an external registry that can fail to read.
    monkeypatch.setattr(
        adapters_git, "git", lambda *a, **kw: subprocess.CompletedProcess(a, 1, "", "unreadable")
    )
    with pytest.raises(VcsError, match="git worktree list failed: unreadable"):
        port.checkouts("target")


def test_req597_signature_drift(repo):
    port, _, _, _ = repo
    assert isinstance(port, Vcs)
    for name, method in Vcs.__dict__.items():
        if not name.startswith("_") and callable(method):
            assert inspect.signature(getattr(type(port), name)) == inspect.signature(method)


def test_req597_fake_starts_no_process(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("MemoryVcs started a process")

    monkeypatch.setattr(subprocess, "Popen", fail)
    port = MemoryVcs(tmp_path)
    old = port.commit()
    head = port.commit(old)
    assert port.update_ref("refs/heads/target", old, None)
    assert port.update_ref("refs/heads/source", head, None)
    path = tmp_path / "checkout"
    port.worktree(path, "target", "source")
    assert port.checkouts("target") == (path,)
    assert port.resolve("HEAD", at=path) == old and port.is_ancestor(old, head)
    assert port.move_branch("target", head, old, allowed=lambda _: True).ok
    assert port.merge_into("source", "target", allowed=lambda _: True).ok
    port.delete_ref("refs/heads/source")
    assert port.resolve("source") is None


def test_req598_same_case_both_implementations(repo):
    test_req595_create_only_ref(repo)
