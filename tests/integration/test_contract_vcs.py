"""One Vcs contract for real offline Git and the in-memory implementation."""

from __future__ import annotations

import inspect
import re
import subprocess
import threading
from pathlib import Path

import pytest

from beads_orch.adapters import git as adapters_git
from beads_orch.adapters.git import GitVcs, ops
from beads_orch.app import gitops
from beads_orch.ports.vcs import AutoMerge, SyncOutcome, Vcs, VcsError
from tests.fakes.vcs import MemoryVcs

pytestmark = [pytest.mark.contract("git"), pytest.mark.component("git")]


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
        port.refs.update(
            {"refs/heads/target": old, "refs/heads/source": head, "refs/heads/human": head}
        )
        port.checkout_map[root] = ("human", False)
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


def test_merge_commit_of_a_merged_and_an_unmerged_tip(repo):
    port, _, old, head = repo
    assert port.merge_commit_of(head, "target") is None
    out = port.merge_into("source", "target", allowed=lambda _: True)
    if isinstance(port, MemoryVcs):
        port.merge_commits[(head, "target")] = out.commit
    assert port.merge_commit_of(head, "target") == out.commit
    assert port.merge_commit_of(old, "target") is None
    assert port.merge_commit_of("0" * 40, "target") is None


def _refs(root):
    return g(root, "for-each-ref")


def test_auto_merge_returns_tree_and_conflicts_and_leaves_nothing(repo, tmp_path, monkeypatch):
    port, root, old, head = repo
    if isinstance(port, MemoryVcs):
        conflict = AutoMerge("f" * 40, ("tracked",))
        port.auto_merges[("ours", "source")] = conflict
        assert port.auto_merge("ours", "source") == conflict
        assert port.auto_merge("ours", "absent") is None
        return
    monkeypatch.setattr(adapters_git.C, "wt_root", tmp_path / "wt", raising=False)
    g(root, "checkout", "-q", "-b", "ours", old)
    (root / "tracked").write_text("ours")
    g(root, "commit", "-qam", "ours")
    g(root, "checkout", "-q", "human")
    refs = _refs(root)
    out = port.auto_merge("ours", "source")
    assert out is not None and out.paths == ("tracked",)
    assert g(root, "cat-file", "-t", out.tree) == "tree"
    assert "<<<<<<<" in g(root, "show", f"{out.tree}:tracked")
    assert port.auto_merge("absent", "source") is None  # git fails
    assert _refs(root) == refs
    assert g(root, "worktree", "list").count("\n") == 0
    assert not list((tmp_path / "wt").glob("*/_automerge-*"))


@pytest.fixture
def automerge_repo(repo, tmp_path, monkeypatch):
    """The git adapter with branches `ours` (conflicts with `source`) and `clean` (does not)."""
    port, root, old, head = repo
    if isinstance(port, MemoryVcs):
        pytest.skip("only the git adapter builds a worktree")
    monkeypatch.setattr(adapters_git.C, "wt_root", tmp_path / "wt", raising=False)
    g(root, "checkout", "-q", "-b", "ours", old)
    (root / "tracked").write_text("ours")
    g(root, "commit", "-qam", "ours")
    g(root, "checkout", "-q", "-b", "clean", old)
    (root / "other").write_text("other")
    g(root, "add", ".")
    g(root, "commit", "-qm", "other")
    g(root, "checkout", "-q", "human")
    return port, root, tmp_path / "wt"


def _snapshot(root):
    return _refs(root), g(root, "worktree", "list", "--porcelain")


@pytest.mark.parametrize(
    ("ours", "theirs", "conflicts"),
    [
        ("refs/heads/clean", "source", ()),
        ("refs/heads/ours", "source", ("tracked",)),
        ("refs/heads/ours", "no-such-branch", None),
    ],
)
def test_req654_auto_merge_moves_no_ref_and_leaves_no_worktree(
    automerge_repo, ours, theirs, conflicts
):
    port, root, wt = automerge_repo
    before = _snapshot(root)
    out = port.auto_merge(ours, theirs)
    assert (out if out is None else out.paths) == conflicts
    assert _snapshot(root) == before
    assert not list(wt.glob("*/_automerge-*"))


def test_req654_auto_merge_worktree_is_below_the_worktree_root(automerge_repo, monkeypatch):
    port, root, wt = automerge_repo
    seen = []
    real = adapters_git.git

    def spy(*args, **kw):
        if args[:2] == ("worktree", "add"):
            seen.append(Path(args[-2]))
        return real(*args, **kw)

    monkeypatch.setattr(adapters_git, "git", spy)
    assert port.auto_merge("refs/heads/ours", "source") is not None
    assert len(seen) == 1 and seen[0].resolve().is_relative_to((wt / "db").resolve())


def test_req654_auto_merge_cleans_up_after_a_failure_in_the_middle(automerge_repo, monkeypatch):
    port, root, wt = automerge_repo
    before = _snapshot(root)
    real = adapters_git.git
    added = []

    def failing(*args, **kw):
        if added and args[:1] == ("write-tree",):
            raise OSError("disk gone")
        if args[:2] == ("worktree", "add"):
            added.append(args)
        return real(*args, **kw)

    monkeypatch.setattr(adapters_git, "git", failing)
    assert port.auto_merge("refs/heads/ours", "source") is None
    assert added
    assert _snapshot(root) == before
    assert not list(wt.glob("*/_automerge-*"))


@pytest.mark.xfail(strict=True, reason="beads-orch-22s2z")
@pytest.mark.parametrize("name", ["-f", "--upload-pack=x", "a..b", "../x"])
def test_req654_auto_merge_hostile_branch_name_runs_no_merge(automerge_repo, monkeypatch, name):
    port, root, wt = automerge_repo
    before = _snapshot(root)
    calls = []
    real = adapters_git.git
    monkeypatch.setattr(adapters_git, "git", lambda *a, **kw: (calls.append(a), real(*a, **kw))[1])
    merges = []
    real_merge = ops.merge_base_into
    monkeypatch.setattr(
        "beads_orch.adapters.git.ops.merge_base_into",
        lambda *a, **kw: (merges.append(a), real_merge(*a, **kw))[1],
    )
    monkeypatch.setattr(
        "beads_orch.app.gitops.merge_base_into",
        lambda *a, **kw: (merges.append(a), real_merge(*a, **kw))[1],
    )
    assert port.auto_merge("refs/heads/ours", name) is None
    assert port.auto_merge(name, "source") is None
    assert merges == []
    assert not any(a[:1] == ("merge",) for a in calls)
    assert _snapshot(root) == before


def test_req655_merge_commit_of_ignores_fast_forward_and_first_parent_only(repo):
    port, root, old, head = repo
    if isinstance(port, MemoryVcs):
        pytest.skip("the memory fake answers from a table")
    # fast-forward: the target moves to the tip without a merge commit
    g(root, "branch", "ff", "target")
    g(root, "update-ref", "refs/heads/ff", head)
    assert port.merge_commit_of(head, "ff") is None
    # the tip merged as the first parent only: a merge commit whose second parent is something else
    g(root, "checkout", "-q", "-b", "side", old)
    (root / "side").write_text("s")
    g(root, "add", ".")
    g(root, "commit", "-qm", "side")
    side = g(root, "rev-parse", "HEAD")
    g(root, "checkout", "-q", "-b", "first", head)
    g(root, "merge", "-q", "--no-ff", "-m", "m", "side")
    assert port.merge_commit_of(head, "first") is None
    assert port.merge_commit_of(side, "first") == g(root, "rev-parse", "first")


@pytest.mark.parametrize("tip", ["zzzz", "-x", "--all", "deadbeef" * 5, "a..b", ""])
def test_req655_merge_commit_of_an_unknown_or_hostile_tip_is_none(repo, tip):
    port, _, _, _ = repo
    assert port.merge_commit_of(tip, "target") is None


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


def test_head_of_a_branch_and_of_head(repo):
    port, root, old, head = repo
    assert port.head("target", at=root) == old
    assert port.head("source", at=root) == head
    assert port.head("HEAD", at=root) == head


def _advance_target(port, root, conflicting):
    """Move `target` to a new commit that merges cleanly into the checkout, or does not."""
    if isinstance(port, GitVcs):
        g(root, "checkout", "-q", "-B", "tmp", "target")
        name, text = ("tracked", "other") if conflicting else ("extra", "x")
        (root / name).write_text(text)
        g(root, "add", ".")
        g(root, "commit", "-qm", "advance")
        g(root, "update-ref", "refs/heads/target", g(root, "rev-parse", "HEAD"))
        g(root, "checkout", "-q", "human")
    else:
        new = port.commit(port.refs["refs/heads/target"])
        port.refs["refs/heads/target"] = new
        if conflicting:
            port.conflicting.add(new)


def test_sync_ok_merged_and_conflict(repo):
    port, root, _, _ = repo
    assert port.sync(root, "target") == SyncOutcome("ok")
    _advance_target(port, root, conflicting=False)
    assert port.sync(root, "target") == SyncOutcome("merged")
    assert port.sync(root, "target") == SyncOutcome("ok")
    _advance_target(port, root, conflicting=True)
    out = port.sync(root, "target")
    assert out.state == "conflict" and out.paths


def test_sync_refuses_a_dirty_checkout(repo):
    port, root, _, _ = repo
    _advance_target(port, root, conflicting=False)
    if isinstance(port, GitVcs):
        (root / "tracked").write_text("dirty")
    else:
        port.checkout_map[root] = ("human", True)
    assert port.sync(root, "target").state == "conflict"


def test_req598_same_case_both_implementations(repo):
    test_req595_create_only_ref(repo)


def test_req130_base_merge_on_accepts_only_orchs_own_base_merge(repo, monkeypatch):
    port, root, old, head = repo
    if isinstance(port, GitVcs):
        monkeypatch.setattr("beads_orch.adapters.git.ops.ref_dir", lambda db: root)
        monkeypatch.setattr("beads_orch.app.gitops.ref_dir", lambda db: root)
        g(root, "checkout", "-q", "-b", "work", "source")
        g(root, "checkout", "-q", "-b", "other", "target")
        (root / "other").write_text("o")
        g(root, "add", "other")
        g(root, "commit", "-qm", "other")
        g(root, "checkout", "-q", "work")
        g(root, "merge", "-q", "--no-edit", "--no-ff", "other")
        merged = g(root, "rev-parse", "HEAD")
        g(root, "branch", "-f", "target", "other")
        g(root, "checkout", "-q", "-b", "undecided", "source")
        (root / "u").write_text("u")
        g(root, "add", "u")
        g(root, "commit", "-qm", "undecided")
        g(root, "merge", "-q", "--no-edit", "--no-ff", "other")
        undecided_merge = g(root, "rev-parse", "HEAD")
    else:
        other = port.commit(old)
        port.refs["refs/heads/target"] = other
        merged = port.commit(head, other)
        undecided_merge = port.commit(port.commit(head), other)
    assert port.base_merge_on(merged, {head}, "target")
    assert not port.base_merge_on(undecided_merge, {head}, "target")
    assert port.base_merge_on(head, {head}, "source")  # no own commit: a fast-forward


# --- security and edge cases (REQ-101, REQ-103, REQ-130, REQ-595, REQ-596) ---------------------

HEX40 = re.compile(r"[0-9a-f]{40}")
FORBIDDEN_FLAGS = {"-f", "--force", "reset", "push"}


class GitRecorder:
    """Wraps `adapters.git.git`; `hook(args)` runs before the real call."""

    def __init__(self, real):
        self.real = real
        self.calls = []
        self.hook = lambda args: None

    def __call__(self, *args, **kw):
        self.calls.append((args, kw.get("cwd")))
        self.hook(args)
        return self.real(*args, **kw)

    def commands(self, name):
        return [a for a, _ in self.calls if a[0] == name]


@pytest.fixture
def gitrepo(repo, monkeypatch):
    port, root, old, head = repo
    if isinstance(port, MemoryVcs):
        pytest.skip("only the git adapter builds git argument lists")
    rec = GitRecorder(adapters_git.git)
    monkeypatch.setattr(adapters_git, "git", rec)
    return port, root, old, head, rec


def _third(root, old):
    """A commit on another line, built without touching a checkout."""
    tree = g(root, "rev-parse", f"{old}^{{tree}}")
    return g(root, "commit-tree", tree, "-p", old, "-m", "other process")


def _assert_safe_calls(rec, root):
    for args, cwd in rec.calls:
        assert not FORBIDDEN_FLAGS.intersection(args)
        assert args[:2] != ("branch", "-f") and args[0] not in {"checkout", "switch", "branch"}
        if args[0] == "update-ref":
            assert cwd != root  # the main checkout is never a cwd of a ref write


@pytest.mark.parametrize("checkouts", [0, 1])
def test_req101_update_ref_has_three_ref_arguments_and_no_forbidden_call(gitrepo, checkouts):
    port, root, old, head, rec = gitrepo
    if checkouts:
        g(root, "worktree", "add", "--force", str(root.parent / "co"), "target")
    out = port.move_branch("target", head, old, allowed=lambda _: True, message="orch: move")
    assert out.ok
    for args in rec.commands("update-ref"):
        refs_args = args[args.index("refs/heads/target") :]
        assert refs_args[0] == "refs/heads/target" and len(refs_args) == 3
        assert all(HEX40.fullmatch(oid) for oid in refs_args[1:])
    assert len(rec.commands("update-ref")) == (0 if checkouts else 1)
    _assert_safe_calls(rec, root)
    if checkouts:  # the move is a fast-forward inside the owned checkout, never in `root`
        assert [c for a, c in rec.calls if a[0] == "merge"] == [root.parent / "co"]


def test_req101_lost_compare_and_swap_keeps_the_other_commit_without_retry(gitrepo):
    port, root, old, head, rec = gitrepo
    other = _third(root, old)

    def move(args):  # the target moves between the read and the update-ref
        if args[0] == "update-ref":
            g(root, "update-ref", "refs/heads/target", other, old)

    rec.hook = move
    out = port.move_branch("target", head, old, allowed=lambda _: True, message="orch: move")
    assert not out.ok and out.kind == "conflict"
    assert out.why == f"target moved: target changed from {old[:12]} while moving to {head[:12]}"
    assert g(root, "rev-parse", "target") == other
    assert len(rec.commands("update-ref")) == 1  # no retry


def test_req101_merge_into_lost_race_leaves_other_commit(gitrepo):
    port, root, old, head, rec = gitrepo
    other = _third(root, old)
    rec.hook = lambda args: (
        g(root, "update-ref", "refs/heads/target", other, old) if args[0] == "update-ref" else None
    )
    out = port.merge_into("source", "target", allowed=lambda _: True)
    assert not out.ok and out.kind == "conflict" and out.commit is None
    assert g(root, "rev-parse", "target") == other
    assert len(rec.commands("update-ref")) == 1


def test_req595_update_ref_create_only_loses_a_concurrent_create(gitrepo):
    port, root, old, head, rec = gitrepo
    rec.hook = lambda args: (
        g(root, "update-ref", "refs/heads/fresh", old) if args[0] == "update-ref" else None
    )
    assert not port.update_ref("refs/heads/fresh", head, None)
    assert g(root, "rev-parse", "fresh") == old
    assert rec.commands("update-ref")[0][-1] == ""  # the all-zero "must not exist" form


@pytest.mark.parametrize("trailer", ["a\r\nb: c", "x\x1b[31m", "ok: 1\nInjected: 2", "\x00"])
def test_req103_malformed_trailer_is_dropped_and_logged(gitrepo, monkeypatch, trailer):
    port, root, _, _, _ = gitrepo
    lines = []
    monkeypatch.setattr(adapters_git, "log", lines.append)
    out = port.merge_into(
        "source", "target", allowed=lambda _: True, trailers=("Good: 1", trailer, "")
    )
    assert out.ok
    assert lines == ["source: dropped a malformed merge trailer"]
    message = g(root, "log", "-1", "--format=%B", "target")
    assert message == "Merge branch 'source' into target\n\nGood: 1"
    assert not any(ord(c) < 32 and c != "\n" for c in message)


@pytest.mark.parametrize("name", ["../x", "-f", "refs/heads/x;y", "x y", "--upload-pack=x"])
def test_req103_hostile_target_name_is_refused_or_never_an_option(gitrepo, name):
    port, root, old, head, rec = gitrepo
    for out in (
        port.merge_into("source", name, allowed=lambda t: t == "target"),
        port.move_branch(name, head, old, allowed=lambda t: t == "target"),
    ):
        assert (out.ok, out.kind) == (False, "refused")
    assert rec.calls == []  # refused before any git call
    # a permissive `allowed` leaves git's own name check: the name is part of a refs/heads/ path
    port.merge_into(name, "target", allowed=lambda _: True)
    port.move_branch(name, head, old, allowed=lambda _: True)
    for args, _ in rec.calls:
        for arg in args:
            assert (
                not arg.startswith("-")
                or arg in {"-m", "-p", "-d", "-z", "--porcelain"}
                or (arg.startswith("--") and "=" not in arg)
            ), arg
            assert (
                name not in arg or arg.startswith("refs/heads/") or arg.endswith(name + "^{commit}")
            )
    assert g(root, "rev-parse", "target") == old
    assert g(root, "rev-parse", "source") == head


def test_req103_two_threads_serialise_on_the_branch_lock(gitrepo):
    port, root, old, head, rec = gitrepo
    g(root, "branch", "source2", head)
    barrier = threading.Barrier(2)
    results = []

    def run(src):
        barrier.wait()
        results.append(port.merge_into(src, "target", allowed=lambda _: True))

    threads = [threading.Thread(target=run, args=(s,)) for s in ("source", "source2")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(r.ok for r in results) == [False, True]
    loser = next(r for r in results if not r.ok)
    assert loser.kind == "conflict" and loser.why.startswith("target moved: target is at")
    assert len(rec.commands("commit-tree")) == 1  # the second merge saw the moved target
    winner = next(r for r in results if r.ok)
    assert g(root, "rev-parse", "target") == winner.commit


def test_req103_different_targets_do_not_block_each_other(gitrepo):
    port, root, old, head, rec = gitrepo
    g(root, "branch", "target2", old)
    g(root, "branch", "source2", head)
    first_in = threading.Event()
    second_done = threading.Event()

    def hook(args):
        if args[0] != "commit-tree":
            return
        if not first_in.is_set():
            first_in.set()  # the first merge waits inside its lock for the other one
            assert second_done.wait(30), "merge into another target was blocked"

    rec.hook = hook
    results = {}

    def run(src, tgt):
        results[tgt] = port.merge_into(src, tgt, allowed=lambda _: True)
        if tgt == "target2":
            second_done.set()

    t1 = threading.Thread(target=run, args=("source", "target"))
    t1.start()
    assert first_in.wait(30)
    t2 = threading.Thread(target=run, args=("source2", "target2"))
    t2.start()
    t1.join(60)
    t2.join(60)
    assert results["target"].ok and results["target2"].ok


def test_req103_delete_ref_removes_only_the_named_ref(repo):
    port, _, old, head = repo
    mine, kept = "refs/orch/replanned/t-1/1", "refs/orch/replanned/t-1/2"
    assert port.update_ref(mine, old, None) and port.update_ref(kept, head, None)
    port.delete_ref(mine)
    assert port.resolve(mine) is None
    assert port.resolve(kept) == head
    assert port.resolve("target") == old and port.resolve("source") == head


@pytest.mark.parametrize("checkouts", ["dirty", 2])
def test_req103_checkout_refusal_writes_nothing(gitrepo, checkouts):
    port, root, old, head, rec = gitrepo
    paths = [root.parent / "one", root.parent / "two"]
    for path in paths[: 1 if checkouts == "dirty" else 2]:
        g(root, "worktree", "add", "--force", str(path), "target")
    if checkouts == "dirty":
        (paths[0] / "tracked").write_text("dirty")
    out = port.move_branch("target", head, old, allowed=lambda _: True, message="m")
    assert (out.ok, out.kind) == (False, "checkout")
    assert not rec.commands("update-ref") and not rec.commands("merge")
    assert g(root, "rev-parse", "target") == old


# --- the detached checkout (ADR-0137 Decision 3) -------------------------------------------------


@pytest.fixture
def detach(repo, monkeypatch, tmp_path):
    """The port and a function that lists the detached checkouts it has open."""
    port, root, old, head = repo
    if isinstance(port, GitVcs):
        monkeypatch.setattr(gitops.C, "wt_root", tmp_path / "wt", raising=False)

        def open_count() -> int:
            return len(list((tmp_path / "wt").glob("*/_change-*")))
    else:

        def open_count() -> int:
            return port.detached_opened - port.detached_closed

    return port, root, old, head, open_count


def test_detached_checkout_is_at_the_tip_and_removed(detach):
    port, root, old, head, open_count = detach
    with port.detached("source") as path:
        assert path.is_dir() and open_count() == 1
        assert port.resolve("HEAD", at=path) == head
        assert port.checkouts("source") == ()  # detached: no branch is checked out there
        if isinstance(port, GitVcs):
            r = subprocess.run(
                ["git", "symbolic-ref", "-q", "HEAD"], cwd=path, capture_output=True, text=True
            )
            assert r.returncode == 1  # a detached HEAD
    assert not path.exists() and open_count() == 0
    assert port.resolve("source") == head


def test_detached_checkout_is_removed_after_an_exception(detach):
    port, _, _, head, open_count = detach
    seen = []
    with pytest.raises(RuntimeError, match="boom"):
        with port.detached("source") as path:
            seen.append(path)
            raise RuntimeError("boom")
    assert not seen[0].exists() and open_count() == 0
    assert port.resolve("source") == head


def test_detached_replaces_a_stale_checkout(detach):
    port, root, _, head, open_count = detach
    if isinstance(port, MemoryVcs):
        return  # the fake picks a fresh directory; there is no fixed path to go stale
    with port.detached("source") as path:
        pass
    g(root, "worktree", "add", "--detach", str(path), "target")
    (path / "stale").write_text("x")
    with port.detached("source") as again:
        assert again == path and not (path / "stale").exists()
        assert port.resolve("HEAD", at=path) == head
    assert not path.exists()
