"""REQ-106 (j): `gitops.foreign_commits` names another open unit's branch whose unmerged commits a
head carries. Temporary git repos; the records, config and open ids are small stand-ins."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.app import gitops
from beads_orch.core import approval as core_approval

pytestmark = pytest.mark.component("git")

DB = "app"


def _g(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)


def _init(path: Path) -> Path:
    path.mkdir()
    _g(path, "init", "-q", "-b", "develop")
    for k, v in (("user.email", "t@example.com"), ("user.name", "T"), ("commit.gpgsign", "false")):
        _g(path, "config", k, v)
    _commit(path, "README.md", "one\n")
    return path


def _commit(repo: Path, name: str, text: str) -> str:
    (repo / name).write_text(text)
    _g(repo, "add", name)
    assert _g(repo, "commit", "-q", "-m", f"add {name}").returncode == 0
    return _g(repo, "rev-parse", "HEAD").stdout.strip()


def _branch(repo: Path, name: str, start: str = "develop") -> None:
    assert _g(repo, "checkout", "-q", "-b", name, start).returncode == 0


def _merge(repo: Path, into: str, other: str) -> None:
    assert _g(repo, "checkout", "-q", into).returncode == 0
    r = _g(repo, "merge", "-q", "--no-ff", "-m", "m", other)
    assert r.returncode == 0, r.stderr


class World:
    """Records, open ids and changes for `foreign_commits`."""

    def __init__(self, monkeypatch, root: Path):
        self.tickets: list = []
        self.changes: list = []
        self.open: dict[str, list[str]] = {DB: []}
        self.paths = {DB: root / "repo"}
        _patched = SimpleNamespace(repos=self.paths, root=root)
        monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
        monkeypatch.setattr("beads_orch.adapters.git.ops.C", _patched)
        monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
        monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: self.paths[db])
        monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: self.paths[db])
        monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: self.paths[db])
        monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
        monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
        monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
        monkeypatch.setattr(gitops, "ticket_repo", lambda s: SimpleNamespace(tickets=self._t))
        monkeypatch.setattr(gitops, "change_repo", lambda s: SimpleNamespace(changes=self._c))
        monkeypatch.setattr(
            gitops, "open_issues", lambda db: [{"id": i} for i in self.open.get(db, [])]
        )

    def _t(self):
        return iter(self.tickets)

    def _c(self, db=None):
        return iter(c for c in self.changes if db is None or c.db == db)

    def ticket(self, tid, branch, db=DB, is_open=True):
        self.tickets.append(SimpleNamespace(ref=SimpleNamespace(db=db, key=tid), branch=branch))
        if is_open:
            self.open.setdefault(db, []).append(tid)

    def change(self, branch, done=False, db=DB):
        self.changes.append(
            SimpleNamespace(db=db, integration=True, done=done, integration_branch=branch)
        )

    def check(self, tid, head, target="develop", **kw):
        return gitops.foreign_commits(DB, tid, {}, head, target, **kw)


@pytest.fixture
def world(tmp_path, monkeypatch):
    repo = _init(tmp_path / "repo")
    w = World(monkeypatch, tmp_path)
    w.repo = repo
    _branch(repo, "feature/a")
    _commit(repo, "a.txt", "a\n")
    _branch(repo, "feature/b")
    _commit(repo, "b1.txt", "b1\n")
    _commit(repo, "b2.txt", "b2\n")
    _g(repo, "checkout", "-q", "feature/a")
    w.ticket("A", "feature/a")
    w.ticket("B", "feature/b")
    return w


def test_req106_j_unmerged_foreign_branch_is_refused(world):
    _merge(world.repo, "feature/a", "feature/b")
    assert world.check("A", "feature/a") == "foreign commits from feature/b"


def test_req106_j_ancestor_commit_of_foreign_tip_is_refused(world):
    _merge(world.repo, "feature/a", "feature/b~1")
    assert world.check("A", "feature/a") == "foreign commits from feature/b"


def test_req106_j_merge_base_already_in_target_is_clean(world):
    assert world.check("A", "feature/a") is None  # base of both is develop


def test_req106_j_shared_base_branch_commit_is_not_foreign(world):
    """Two units that both merged a newer develop share it; it is not foreign (beads-orch-unnz1)."""
    repo = world.repo
    _g(repo, "checkout", "-q", "-b", "change/x", "develop")
    _commit(repo, "x.txt", "x\n")
    _g(repo, "checkout", "-q", "develop")
    _commit(repo, "d.txt", "d\n")  # develop moves on, change/x does not have it yet
    _branch(repo, "feature/x.9", "change/x")
    _merge(repo, "feature/x.9", "develop")  # the merge-develop unit of change/x
    _merge(repo, "feature/b", "develop")  # another open unit merged the same develop
    world.tickets.clear()
    world.open[DB].clear()
    world.ticket("X.9", "feature/x.9")
    world.ticket("B", "feature/b")
    assert world.check("X.9", "feature/x.9", target="change/x") is None
    _merge(repo, "feature/x.9", "feature/b")  # B's own commits are still foreign
    assert world.check("X.9", "feature/x.9", target="change/x") == "foreign commits from feature/b"


def test_req106_j_closed_unit_is_not_considered(world):
    _merge(world.repo, "feature/a", "feature/b")
    world.open[DB].remove("B")
    assert world.check("A", "feature/a") is None


def test_req106_j_ancestor_ticket_branch_is_exempt(world):
    world.tickets.clear()
    world.open[DB].clear()
    world.ticket("x", "feature/b")
    world.ticket("x.1", "feature/a")
    _merge(world.repo, "feature/a", "feature/b")
    assert world.check("x.1", "feature/a") is None


def test_req106_j_integration_branch_and_own_commits_are_clean(world):
    _g(world.repo, "checkout", "-q", "-b", "change/c", "develop")
    _commit(world.repo, "c.txt", "c\n")
    _g(world.repo, "checkout", "-q", "feature/a")
    _merge(world.repo, "feature/a", "change/c")
    world.tickets.clear()
    world.open[DB].clear()
    world.ticket("A", "feature/a")
    world.change("change/c")
    assert world.check("A", "feature/a", target="change/c") is None
    assert world.check("A", "feature/a", own=["change/c"]) is None


def test_req106_j_other_open_changes_integration_branch_is_refused(world):
    _g(world.repo, "checkout", "-q", "-b", "change/other", "develop")
    _commit(world.repo, "o.txt", "o\n")
    _merge(world.repo, "feature/a", "change/other")
    world.change("change/other")
    assert world.check("A", "feature/a") == "foreign commits from change/other"
    world.changes[-1].done = True
    assert world.check("A", "feature/a") is None


def test_req106_j_shared_git_db_considered_separate_git_db_not(world, tmp_path):
    _merge(world.repo, "feature/a", "feature/b")
    world.tickets.clear()
    world.open[DB].clear()
    world.ticket("A", "feature/a")
    world.paths["other"] = world.repo  # shares the .git
    world.ticket("B", "feature/b", db="other")
    assert world.check("A", "feature/a") == "foreign commits from feature/b"
    world.paths["other"] = _init(tmp_path / "own-git")  # its own .git
    assert world.check("A", "feature/a") is None


def test_req106_j_failing_git_answer_refuses(world, monkeypatch):
    _merge(world.repo, "feature/a", "feature/b")
    real = gitops.git

    def fake(*args, **kw):
        if args[0] == "merge-base":
            return subprocess.CompletedProcess(args, 128, "", "fatal")
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.app.gitops.git", fake)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", fake)
    monkeypatch.setattr("beads_orch.app.gitops.git", fake)
    assert world.check("A", "feature/a") == "foreign commits not checked: git failed for feature/b"


def test_req106_j_branch_name_in_text_is_cleaned(world, monkeypatch):
    bad = "feature/b\x1b[31m"
    world.tickets[-1].branch = bad
    real = gitops.git

    def fake(*args, **kw):
        if args[0] == "rev-parse" and "--verify" in args:
            return subprocess.CompletedProcess(args, 0, "x\n", "")
        if args[0] == "merge-base":
            return subprocess.CompletedProcess(args, 128, "", "fatal")
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.app.gitops.git", fake)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", fake)
    monkeypatch.setattr("beads_orch.app.gitops.git", fake)
    out = world.check("A", "feature/a")
    assert out == f"foreign commits not checked: git failed for {core_approval.clean(bad)}"
    assert "\x1b" not in out


def test_req106_j_criss_cross_second_merge_base_is_refused(world):
    repo = world.repo
    _g(repo, "checkout", "-q", "develop")
    _branch(repo, "feature/c", "develop")
    _commit(repo, "x.txt", "x\n")
    _g(repo, "checkout", "-q", "develop")
    y = _commit(repo, "y.txt", "y\n")
    _g(repo, "checkout", "-q", "feature/c")
    _merge(repo, "feature/c", "develop")
    _commit(repo, "c2.txt", "c2\n")
    _g(repo, "checkout", "-q", "-b", "feature/d", y)
    _merge(repo, "feature/d", "feature/c~2")  # only C's commit X, not C's tip
    world.ticket("D", "feature/d")
    world.ticket("C", "feature/c")
    assert world.check("D", "feature/d") == "foreign commits from feature/c"


def test_req106_j_failing_common_dir_refuses(world, monkeypatch):
    real = gitops.git

    def fake(*args, **kw):
        if args[0] == "rev-parse" and "--git-common-dir" in args:
            return subprocess.CompletedProcess(args, 128, "", "fatal")
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.app.gitops.git", fake)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", fake)
    monkeypatch.setattr("beads_orch.app.gitops.git", fake)
    out = world.check("A", "feature/a")
    assert out == "foreign commits not checked: git failed for develop"
