"""REQ-270, PD3, PD11: the in-process lock of one (repo, branch) in `merge_into` and
`sync_integration`.

Concurrency is shown by the order of events: a thread is held inside its Git call until the
other thread had its chance to run; no assertion looks at a duration.
"""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.adapters import git as adapters_git
from beads_orch.app import gitops
from beads_orch.store.changes import changes as change_repo
from tests.fakes.vcs import merge_into as _vcs_merge_into
from tests.integration.test_gitops import patch_vcs

pytestmark = pytest.mark.component("git")


def g(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo: Path, name: str, text: str) -> str:
    (repo / name).write_text(text)
    g(repo, "add", name)
    g(repo, "commit", "-qm", name)
    return g(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = tmp_path / "repo"
    r.mkdir()
    g(r, "init", "-q", "-b", "develop")
    g(r, "config", "user.name", "Test")
    g(r, "config", "user.email", "test@example.com")
    g(r, "config", "commit.gpgsign", "false")
    commit(r, "tracked", "base\n")
    g(r, "branch", "release")  # a second target at the same commit
    g(r, "checkout", "-qb", "feature/x")
    commit(r, "added", "feature\n")
    g(r, "checkout", "-qb", "human", "develop")  # no target is checked out
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: r)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: r)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: r)
    monkeypatch.setattr(adapters_git, "repo_path", lambda db: r)
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    _patched = SimpleNamespace(wt_root=tmp_path / "worktrees")
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr("beads_orch.adapters.git.ops.C", _patched)
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda msg: None)
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", lambda msg: None)
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda msg: None)
    return r


class Hold:
    """Hold the first thread named `who` at its first Git call (`when`) until `release`."""

    def __init__(self, monkeypatch, who: str, when: str):
        self.events: list[tuple[str, str]] = []
        self.inside = threading.Event()
        self.release = threading.Event()
        self.who, self.when, self.held = who, when, False
        self.real = gitops.git
        monkeypatch.setattr("beads_orch.app.gitops.git", self.git)
        monkeypatch.setattr("beads_orch.adapters.git.ops.git", self.git)
        monkeypatch.setattr("beads_orch.app.gitops.git", self.git)
        monkeypatch.setattr(adapters_git, "git", self.git)

    def git(self, *args, **kw):
        name = threading.current_thread().name
        if name == self.who and args[0] == self.when and not self.held:
            self.held = True
            self.events.append((name, "hold"))
            self.inside.set()
            assert self.release.wait(10)
        self.events.append((name, args[0]))
        return self.real(*args, **kw)

    def run(self, first, second, *, second_finishes_while_held: bool):
        t1 = threading.Thread(target=first, name=self.who)
        t2 = threading.Thread(target=second, name="second")
        t1.start()
        try:
            assert self.inside.wait(10)
            t2.start()
            if second_finishes_while_held:
                t2.join(10)
                assert not t2.is_alive()
        finally:
            self.release.set()
            t1.join(10)
            if t2.ident is not None:
                t2.join(10)
        assert not t1.is_alive() and not t2.is_alive()
        return [e for e in self.events if e[1] != "hold"]


def test_req270_merges_into_one_branch_run_one_after_another(repo, monkeypatch):
    hold = Hold(monkeypatch, "first", "rev-parse")
    results: dict[str, tuple] = {}

    def merge(tag):
        return lambda: results.__setitem__(
            tag, _vcs_merge_into("db", "feature/x", "develop", allowed=lambda _b: True)
        )

    events = hold.run(merge("first"), merge("second"), second_finishes_while_held=False)
    names = [n for n, _ in events]
    assert names == sorted(names, key=lambda n: n != "first")  # all of first, then all of second
    assert results["first"] == (True, "", "")
    assert results["second"][:2] == (False, "conflict")  # the first merge moved the target
    assert results["second"][2].startswith("target moved:")


def test_req270_merges_into_two_branches_may_overlap(repo, monkeypatch):
    hold = Hold(monkeypatch, "first", "rev-parse")
    results: dict[str, tuple] = {}

    def merge(tag, target):
        return lambda: results.__setitem__(
            tag, _vcs_merge_into("db", "feature/x", target, allowed=lambda _b: True)
        )

    events = hold.run(
        merge("first", "develop"), merge("second", "release"), second_finishes_while_held=True
    )
    # the second merge ran to its end while the first one was still held in its first call
    assert events[0][0] == "second" and events[-1][0] == "first"
    assert results["first"] == results["second"] == (True, "", "")
    assert g(repo, "rev-parse", "develop") != g(repo, "rev-parse", "release")


def _advance_integration(repo):
    g(repo, "checkout", "-q", "develop")
    commit(repo, "b.py", "base\n")
    g(repo, "checkout", "-q", "human")


def _sync(rec):
    def sync():
        s = {"specs": {"db:change": rec}}
        return gitops.sync_integration("db", change_repo(s).get("db", "change"), s)

    return sync


def _hold_move_branch(monkeypatch, hold: Hold):
    """Make the sync thread hold inside `_move_branch`, i.e. while it owns the branch lock."""

    def move(real, *args, **kw):
        if threading.current_thread().name == hold.who:
            hold.events.append((hold.who, "move-in"))
            hold.inside.set()
            assert hold.release.wait(10)
        return real.move_branch(*args, **kw)

    patch_vcs(monkeypatch, move_branch=move)


def test_req270_sync_integration_and_merge_into_on_one_branch_are_ordered(repo, monkeypatch):
    _advance_integration(repo)
    g(repo, "branch", "other", "feature/x")
    g(repo, "checkout", "-q", "other")
    commit(repo, "o.py", "other\n")
    g(repo, "checkout", "-q", "human")
    rec = {"integration_branch": "feature/x", "epic": "epic", "integration": True}
    hold = Hold(monkeypatch, "first", "never")
    _hold_move_branch(monkeypatch, hold)
    results: dict[str, tuple] = {}

    def merge():
        results["merge"] = _vcs_merge_into("db", "other", "feature/x", allowed=lambda _b: True)

    events = hold.run(_sync(rec), merge, second_finishes_while_held=False)
    names = [n for n, _ in events]
    assert "first" in names and "second" in names
    assert names == sorted(names, key=lambda n: n != "first")  # the move ends before the merge
    assert results["merge"][:2] == (False, "conflict")  # feature/x moved; `other` lacks the merge


def test_req270_sync_integration_and_merge_into_on_two_branches_may_overlap(repo, monkeypatch):
    _advance_integration(repo)
    rec = {"integration_branch": "feature/x", "epic": "epic", "integration": True}
    hold = Hold(monkeypatch, "first", "never")
    _hold_move_branch(monkeypatch, hold)
    results: dict[str, tuple] = {}

    def merge():
        results["merge"] = _vcs_merge_into("db", "feature/x", "release", allowed=lambda _b: True)

    # the sync thread stands inside the move of feature/x while another merge into release ends
    hold.run(_sync(rec), merge, second_finishes_while_held=True)
    assert results["merge"] == (True, "", "")


def test_req270_target_moved_by_another_process_still_fails_the_swap(repo, monkeypatch):
    tree = g(repo, "rev-parse", "develop^{tree}")
    old = g(repo, "rev-parse", "develop")
    other = g(repo, "commit-tree", tree, "-p", old, "-m", "moved by another process")
    real = gitops.git

    def git(*args, **kw):
        if args[0] == "update-ref":  # another process moves the target just before the swap
            g(repo, "update-ref", "refs/heads/develop", other, old)
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.app.gitops.git", git)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", git)
    monkeypatch.setattr("beads_orch.app.gitops.git", git)
    monkeypatch.setattr(adapters_git, "git", git)
    ok, kind, why = _vcs_merge_into("db", "feature/x", "develop", allowed=lambda _b: True)
    assert (ok, kind) == (False, "conflict") and why.startswith("target moved:")
    assert g(repo, "rev-parse", "develop") == other
    # the failed move released the branch lock: the next call is not blocked
    monkeypatch.setattr("beads_orch.app.gitops.git", real)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", real)
    monkeypatch.setattr("beads_orch.app.gitops.git", real)
    monkeypatch.setattr(adapters_git, "git", real)
    done = []
    t = threading.Thread(
        target=lambda: done.append(
            _vcs_merge_into("db", "feature/x", "release", allowed=lambda _b: True)
        )
    )
    t.start()
    t.join(10)
    assert not t.is_alive() and done == [(True, "", "")]
