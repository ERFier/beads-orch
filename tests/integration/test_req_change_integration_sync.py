"""REQ-105, REQ-102 (c), REQ-104 (e), REQ-101 (a): base conflicts and holds on integration branches.

The flow tests run `orch` against the fakes with `integration_branches = true`; the unit tests
use temporary git repositories with every `util.git` call of `gitops` recorded.
"""

from __future__ import annotations

import re
import subprocess
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.adapters import git as adapters_git
from beads_orch.adapters.git import ops
from beads_orch.app import gate as gates
from beads_orch.app import gitops
from beads_orch.platform import config
from beads_orch.store.changes import changes as change_repo
from beads_orch.store.tickets import tickets
from tests.e2e.test_flow_change_integration import (
    BRANCH,
    KEY,
    REPO,
    _attempts,
    _configure,
    _contains_develop,
    _drive_one_member,
    _git,
    _land_on_develop,
    _member_states,
    _plan,
    _rev,
    _state,
    _states,
    _titled,
)
from tests.fakes.vcs import merge_into as _vcs_merge_into
from tests.integration.test_gitops import patch_vcs

pytestmark = pytest.mark.component("change")

HEX40 = re.compile(r"[0-9a-f]{40}")
NOTE = "NOTIFY Ticket needs you"


def _sync(key, rec):
    """`sync_integration` over the stored entry `rec`; every write reaches `rec` itself."""
    s = {"specs": {key: rec}}
    return gitops.sync_integration("db", change_repo(s).get("db", key.partition(":")[2]), s)


def _no_merge_head(ws):
    root = ws.root / REPO / ".git"
    assert not list(root.rglob("MERGE_HEAD"))


def _no_orch_merge_head(ws):
    """No MERGE_HEAD in the main repo or a change sync worktree; member worktrees may keep one.

    A member worktree may keep MERGE_HEAD because the conflict is left for its agent
    (beads-orch-c3pex).
    """
    git = ws.root / REPO / ".git"
    assert not (git / "MERGE_HEAD").exists()
    assert not list((git / "worktrees").glob("_change-*/MERGE_HEAD"))


def _no_change_worktrees(ws):
    assert not list(ws.root.rglob("_change-*"))
    assert "_change-" not in _git(ws, "worktree", "list", "--porcelain")


def _manual_merge(ws, tmp_path):
    """The human merges develop into feature branch by hand (conflicts resolved with ours)."""
    manual = tmp_path / "manual"
    _git(ws, "worktree", "add", "-q", "--detach", str(manual), BRANCH)
    subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@example.com"]
        + ["merge", "-X", "ours", "--no-edit", "develop"],
        cwd=manual,
        capture_output=True,
        text=True,
        check=True,
    )
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=manual, capture_output=True, text=True, check=True
    ).stdout.strip()
    _git(ws, "branch", "-f", BRANCH, head)
    _git(ws, "worktree", "remove", "--force", str(manual))
    return head


# ------------------------------------------------------------------ REQ-105 flow


def test_req105_conflict_holds_dispatch_and_merge_and_notifies_once(workspace):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    _drive_one_member(ws)
    _land_on_develop(ws, "1.1.py", "1.2.py", "2.1.py")
    open_ids = [i for i, st in _member_states(ws).items() if st != "closed"]
    assert open_ids
    # a member that already waits for its merge
    ws.bd(REPO, "label", "add", open_ids[0], "ready-to-merge")
    before = {
        "members": _member_states(ws),
        "attempts": _attempts(ws),
        "branch": _rev(ws, BRANCH),
        "develop": _rev(ws, "develop"),
    }
    first = ws.orch("run", "--once")
    second = ws.orch("run", "--once")
    third = ws.orch("run", "--once")

    rec = _state(ws)["specs"][KEY]
    assert rec["conflict"] and all(p.endswith(".py") for p in rec["conflict"])
    assert _member_states(ws) == before["members"]
    assert _attempts(ws) == before["attempts"]
    assert _rev(ws, BRANCH) == before["branch"]
    assert _rev(ws, "develop") == before["develop"]
    epic = ws.issues(REPO)[rec["epic"]]
    assert "needs-human" in epic["labels"]
    # (b) the same conflict on later passes does not notify again
    assert first.count(NOTE) == 1
    assert second.count(NOTE) == 0 and third.count(NOTE) == 0
    for path in rec["conflict"]:
        assert path in first
    _no_merge_head(ws)
    _no_change_worktrees(ws)


def test_req105_hold_clears_after_a_manual_merge_and_next_ticket_starts_from_it(
    workspace, tmp_path
):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    _drive_one_member(ws)
    _land_on_develop(ws, "1.1.py", "1.2.py", "2.1.py")
    closed_before = len([x for x in _states(ws) if x == "closed"])
    ws.orch("run", "--once")
    rec = _state(ws)["specs"][KEY]
    assert rec["conflict"]

    manual = _manual_merge(ws, tmp_path)
    assert _contains_develop(ws)
    for _ in range(10):
        ws.orch("run", "--once")
        if len([x for x in _states(ws) if x == "closed"]) > closed_before:
            break
    rec = _state(ws)["specs"][KEY]
    assert "conflict" not in rec
    assert "needs-human" not in ws.issues(REPO)[rec["epic"]]["labels"]
    assert len([x for x in _states(ws) if x == "closed"]) > closed_before
    # the new member was merged into feature/x on top of the human's merge commit
    assert _git(ws, "merge-base", "--is-ancestor", manual, BRANCH) == ""
    second_parent = _rev(ws, f"{BRANCH}^2")
    assert _git(ws, "merge-base", "--is-ancestor", manual, second_parent) == ""
    _no_orch_merge_head(ws)
    _no_change_worktrees(ws)


# ------------------------------------------------------------------ REQ-104 (e) flow


def test_req104_release_of_a_blocked_change_with_a_still_invalid_name(workspace):
    ws = workspace()
    _configure(ws)
    # a foreign branch of the same name makes the name unusable
    _git(ws, "branch", BRANCH, "develop")
    # a commit of its own makes it foreign (a branch at a base commit is adopted, mf3l)
    _own = _git(
        ws,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@t",
        "commit-tree",
        "-p",
        BRANCH,
        "-m",
        "own",
        f"{BRANCH}^{{tree}}",
    )
    _git(ws, "update-ref", f"refs/heads/{BRANCH}", _own)
    foreign = _rev(ws, BRANCH)
    _plan(ws)
    develop = _rev(ws, "develop")
    for _ in range(3):
        ws.orch("run", "--once", "--max", "1")
        if _state(ws)["specs"][KEY].get("blocked"):
            break
    rec = _state(ws)["specs"][KEY]
    assert rec.get("blocked")
    epic = rec["epic"]
    assert "needs-human" in ws.issues(REPO)[epic]["labels"]

    ws.bd(REPO, "label", "remove", epic, "needs-human")
    for _ in range(4):
        ws.orch("run", "--once")
    rec = _state(ws)["specs"][KEY]
    assert "integration" not in rec and "blocked" not in rec
    assert "needs-human" not in ws.issues(REPO)[epic]["labels"]
    assert _rev(ws, BRANCH) == foreign
    # the members now run on develop: nothing was merged into any integration branch
    members = _titled(ws, "Implement spec task")
    assert members
    assert _rev(ws, "develop") == develop
    assert _git(ws, "rev-list", "--count", f"develop..{BRANCH}") == "1"  # only its own commit


# ------------------------------------------------------------------ unit tests with a recorder


def g(cwd, *args):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo, name, text):
    (repo / name).write_text(text)
    g(repo, "add", name)
    g(repo, "-c", "commit.gpgsign=false", "commit", "-qm", name)


class Recorder:
    def __init__(self, real):
        self.real = real
        self.calls: list[tuple[tuple, Path]] = []
        self.before = lambda args, kw: None

    def __call__(self, *args, **kw):
        self.calls.append((args, Path(kw["cwd"])))
        self.before(args, kw)
        return self.real(*args, **kw)

    def named(self, *prefix):
        return [(a, c) for a, c in self.calls if a[: len(prefix)] == prefix]


@pytest.fixture
def world(tmp_path, monkeypatch):
    """develop, feature/x (integration branch), feature/m (a member); main checkout on `human`."""
    repo = tmp_path / "repo"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "develop")
    g(repo, "config", "user.name", "T")
    g(repo, "config", "user.email", "t@example.com")
    commit(repo, "README.md", "one\n")
    g(repo, "branch", "feature/x")
    g(repo, "checkout", "-q", "-b", "feature/m", "feature/x")
    commit(repo, "m.py", "member\n")
    g(repo, "checkout", "-q", "-b", "human", "develop")
    wt_root = tmp_path / "worktrees"
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr(adapters_git, "repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    _patched = SimpleNamespace(wt_root=wt_root, general={}, repos={})
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr("beads_orch.adapters.git.ops.C", _patched)
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr(config.C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(config.C, "state_file", tmp_path / "data" / "state.json", raising=False)
    notes: list[tuple] = []
    labels: list[tuple] = []
    import beads_orch.app.kinds.common  # noqa: F401  (import before needs_human is patched)

    monkeypatch.setattr(gitops, "needs_human", lambda *a: notes.append(a))
    monkeypatch.setattr(gitops, "label_rm", lambda *a: labels.append(("rm",) + a))
    monkeypatch.setattr(gitops, "label_add", lambda *a: labels.append(("add",) + a))
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda *a: None)
    monkeypatch.setattr(gitops, "emit", lambda *a, **k: None)
    rec = Recorder(gitops.git)
    monkeypatch.setattr("beads_orch.app.gitops.git", rec)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", rec)
    monkeypatch.setattr("beads_orch.app.gitops.git", rec)
    monkeypatch.setattr(adapters_git, "git", rec)
    rec_state = {
        "integration": True,
        "epic": "e-1",
        "integration_branch": "feature/x",
        "tickets": {"db-1.1": ["1.1"]},
    }
    return SimpleNamespace(
        repo=repo,
        wt_root=wt_root,
        rec=rec,
        notes=notes,
        labels=labels,
        record=rec_state,
        state={"specs": {"db:openspec/changes/x": rec_state}},
    )


def advance_base(w, name="b.py"):
    g(w.repo, "checkout", "-q", "develop")
    commit(w.repo, name, "base\n")
    g(w.repo, "checkout", "-q", "human")


def conflicting_base(w):
    g(w.repo, "checkout", "-q", "feature/x")
    commit(w.repo, "a.py", "feature\n")
    g(w.repo, "checkout", "-q", "feature/m")
    g(w.repo, "merge", "-q", "--no-edit", "feature/x")
    g(w.repo, "checkout", "-q", "develop")
    commit(w.repo, "a.py", "base\n")
    g(w.repo, "checkout", "-q", "human")


def inject_human_commit(w, name="feature/x"):
    """Before the first update-ref, a human adds a commit to `name` (the compare-and-swap loses)."""
    done = []

    def before(args, kw):
        if args[0] == "update-ref" and not done:
            old = g(w.repo, "rev-parse", f"refs/heads/{name}")
            tree = g(w.repo, "rev-parse", f"{old}^{{tree}}")
            new = g(w.repo, "commit-tree", tree, "-p", old, "-m", "human")
            g(w.repo, "update-ref", f"refs/heads/{name}", new, old)
            done.append(new)

    w.rec.before = before
    return done


def assert_only_feature_x_moved(w, ref="refs/heads/feature/x"):
    updates = w.rec.named("update-ref")
    assert updates
    for args, _ in updates:
        assert args[-3] == ref
        assert HEX40.fullmatch(args[-2]) and HEX40.fullmatch(args[-1])
        assert len(args) == 6 and args[1] == "-m"
        assert not {"-d", "--stdin", "-f", "--force"} & set(args)


def assert_confined(w):
    root = (w.wt_root / "db").resolve()
    for args, cwd in w.rec.calls:
        if args[:2] == ("worktree", "remove"):
            assert args[2] == "--force"
            assert Path(args[3]).resolve().is_relative_to(root)
        if "merge" in args:
            assert cwd.resolve().is_relative_to(root)
            assert cwd.resolve() != w.repo.resolve()
        assert not {"push", "reset", "checkout"} & set(args)


def test_req101_sync_integration_calls_are_confined(world):
    advance_base(world)
    g(world.repo, "checkout", "-q", "feature/x")
    commit(world.repo, "a.py", "feature\n")
    g(world.repo, "checkout", "-q", "human")
    assert _sync("db:openspec/changes/x", world.record)[0] == "merged"
    assert_only_feature_x_moved(world)
    assert_confined(world)
    assert world.rec.named("worktree", "remove", "--force")
    assert not list(world.repo.joinpath(".git").rglob("MERGE_HEAD"))


def test_req101_member_merge_calls_are_confined(world):
    assert _vcs_merge_into("db", "feature/m", "feature/x", allowed=lambda _b: True)[0] is True
    assert_only_feature_x_moved(world)
    assert not [a for a, _ in world.rec.calls if "merge" in a]
    assert_confined(world)


def test_req102_sync_integration_keeps_a_human_commit_and_retries(world):
    advance_base(world)
    done = inject_human_commit(world)
    assert _sync("db:openspec/changes/x", world.record) == ("retry", [])
    assert g(world.repo, "rev-parse", "feature/x") == done[0]
    assert world.labels == [] and world.notes == []
    assert "conflict" not in world.record
    assert_confined(world)
    assert not list(world.wt_root.rglob("_change-*"))


def test_req102_member_merge_loses_the_swap_and_waits_with_its_label(world, monkeypatch):
    g(world.repo, "checkout", "-q", "develop")
    g(world.repo, "branch", "-f", "feature/x", "develop")
    g(world.repo, "checkout", "-q", "human")
    g(world.repo, "branch", "-f", "feature/m", "develop")
    g(world.repo, "checkout", "-q", "feature/m")
    commit(world.repo, "m.py", "member\n")
    g(world.repo, "checkout", "-q", "human")
    wt = world.wt_root / "wt"
    g(world.repo, "worktree", "add", "-q", str(wt), "feature/m")
    done = inject_human_commit(world)
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    monkeypatch.setattr(gitops, "worktree", lambda db, i, st, base=None: (str(wt), "feature/m"))
    monkeypatch.setattr(ops, "ensure_base", lambda db, path, base=None: ("ok", []))
    monkeypatch.setattr(gates, "run_gate", lambda *a, **k: (True, "", "code"))
    closed = []
    monkeypatch.setattr(gitops, "bd_close", lambda *a: closed.append(a))

    ok, why, kind = gitops.do_merge("db", "db-1.1", world.state)
    assert (ok, kind) == (False, "moved")
    assert closed == []
    assert g(world.repo, "rev-parse", "feature/x") == done[0]
    assert gitops.route_merge_failure("db", {"id": "db-1.1"}, world.state, why, kind) == "waiting"
    assert ("add", "db", "db-1.1", "ready-to-merge") in world.labels
    assert not [x for x in world.labels if x[-1] == "needs-human" and x[0] == "add"]
    assert world.notes == []


def test_req105_unit_conflict_hold_leaves_nothing_behind(world, monkeypatch):
    conflicting_base(world)
    before = g(world.repo, "rev-parse", "feature/x")
    rec, key = world.record, "db:openspec/changes/x"
    assert _sync(key, rec) == ("conflict", ["a.py"])
    assert _sync(key, rec) == ("conflict", ["a.py"])
    assert len(world.notes) == 1 and "a.py" in world.notes[0][2]
    assert rec["conflict"] == ["a.py"]
    assert g(world.repo, "rev-parse", "feature/x") == before
    assert not list(world.repo.joinpath(".git").rglob("MERGE_HEAD"))
    assert not list(world.wt_root.rglob("_change-*"))
    assert world.rec.named("update-ref") == []
    assert_confined(world)

    # the hold: no worktree for a member, no merge into the integration branch
    monkeypatch.setattr(gitops, "worktree", lambda *a, **k: pytest.fail("a worktree was created"))
    assert gitops.ticket_worktree("db", {"id": "db-1.1"}, world.state) is None
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    ok, _, kind = gitops.do_merge("db", "db-1.1", world.state, "feature/x")
    assert (ok, kind) == (False, "change")
    assert world.rec.named("update-ref") == []
    assert g(world.repo, "rev-parse", "feature/x") == before
    assert gitops.held_change("db", "db-1.1", world.state) is not None


def test_req105_unit_clean_base_change_is_in_the_branch_before_the_next_worktree(
    world, monkeypatch
):
    advance_base(world)
    assert (
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", "develop", "feature/x"], cwd=world.repo
        ).returncode
        != 0
    )
    created: list[str] = []

    def fake(db, i, st, base=None):
        done = subprocess.run(
            ["git", "merge-base", "--is-ancestor", "develop", "feature/x"], cwd=world.repo
        )
        assert done.returncode == 0
        assert base == "feature/x"
        created.append(i["id"])
        return world.wt_root / "db" / "db-1.1", "feature/m"

    monkeypatch.setattr(gitops, "worktree", fake)
    monkeypatch.setattr(gitops, "update_checkout", lambda path, ref: "")  # fake path, no checkout
    assert gitops.ticket_worktree("db", {"id": "db-1.1"}, world.state) is not None
    assert created == ["db-1.1"]


def test_req105_unit_busy_integration_branch_defers_the_dispatch(world, monkeypatch):
    from beads_orch.app import pool

    advance_base(world)
    created: list[str] = []
    logs: list[str] = []
    monkeypatch.setattr("beads_orch.app.gitops.log", logs.append)

    def fake(db, i, st, base=None):
        created.append(base)
        return world.wt_root / "db" / i["id"], "feature/m"

    monkeypatch.setattr(gitops, "worktree", fake)
    monkeypatch.setattr(gitops, "update_checkout", lambda path, ref: "")
    p = pool.Pool()
    pool.install_pool(p)
    try:
        branch_tip = g(world.repo, "rev-parse", "feature/x")
        tickets(world.state).ticket("db", "db-1.1")  # the entry the repository creates on read
        record_before = deepcopy(world.state)
        with p.claim({"target:db:feature/x"}, wait=False, stopping=lambda: False) as owned:
            assert owned
            assert gitops.ticket_worktree("db", {"id": "db-1.1"}, world.state) is None
            assert g(world.repo, "rev-parse", "feature/x") == branch_tip
            assert world.state == record_before
        assert logs == ["db-1.1: feature/x is merging; dispatch deferred until the base is synced"]
        assert created == []

        assert gitops.ticket_worktree("db", {"id": "db-1.1"}, world.state) is not None
        assert created == ["feature/x"]
        assert (
            g(world.repo, "rev-parse", "develop")
            in g(world.repo, "log", "--format=%H", "feature/x").splitlines()
        )
    finally:
        pool.uninstall_pool()


def test_rerun_of_a_member_with_an_existing_worktree_syncs_the_moved_base(world):
    """beads-orch-v09gp: the base moved after the member's worktree was made; a rerun brings
    the new base commit into the integration branch and the member checkout."""
    world.record["integration_branch"] = "feature/x"
    path, _ = gitops.worktree("db", {"id": "db-1.1"}, world.state, base="feature/x")
    assert path.exists()
    advance_base(world)
    new = g(world.repo, "rev-parse", "develop")
    assert gitops.ticket_worktree("db", {"id": "db-1.1"}, world.state) is not None
    assert new in g(world.repo, "log", "--format=%H", "feature/x").splitlines()
    assert (world.wt_root / "db" / "db-1.1" / "b.py").exists()
    assert g(world.wt_root / "db" / "db-1.1", "merge-base", "--is-ancestor", new, "HEAD") == ""


def test_rerun_of_a_member_whose_worktree_is_gone_but_branch_is_stale_gets_the_moved_base(world):
    """beads-orch-v09gp: the member worktree was removed, its branch kept; the base moved."""
    world.record["integration_branch"] = "feature/x"
    path, br = gitops.worktree("db", {"id": "db-1.1"}, world.state, base="feature/x")
    g(world.repo, "worktree", "remove", "--force", str(path))
    assert not path.exists()
    advance_base(world)
    new = g(world.repo, "rev-parse", "develop")
    got = gitops.ticket_worktree("db", {"id": "db-1.1"}, world.state)
    assert got is not None
    assert g(got[0], "merge-base", "--is-ancestor", new, "HEAD") == ""
    assert (got[0] / "b.py").exists()


def test_rerun_of_a_member_with_a_dirty_worktree_is_deferred_and_keeps_its_work(world, monkeypatch):
    world.record["integration_branch"] = "feature/x"
    path, _ = gitops.worktree("db", {"id": "db-1.1"}, world.state, base="feature/x")
    (path / "README.md").write_text("my work\n")
    head = g(path, "rev-parse", "HEAD")
    advance_base(world)
    logs: list[str] = []
    monkeypatch.setattr("beads_orch.app.gitops.log", logs.append)
    assert gitops.ticket_worktree("db", {"id": "db-1.1"}, world.state) is None
    assert (path / "README.md").read_text() == "my work\n"
    assert g(path, "rev-parse", "HEAD") == head
    assert any(str(path) in line and "rerun deferred" in line for line in logs)


def test_req105_unit_hold_clears_once_base_is_an_ancestor(world, monkeypatch):
    conflicting_base(world)
    rec, key = world.record, "db:openspec/changes/x"
    _sync(key, rec)
    monkeypatch.setattr("beads_orch.app.gitops.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.adapters.git.ops.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.gitops.all_dbs", lambda: ["db"])
    gitops.check_changes(world.state)
    assert rec["conflict"] == ["a.py"]
    g(world.repo, "checkout", "-q", "feature/x")
    g(world.repo, "merge", "-q", "-X", "ours", "--no-edit", "develop")
    g(world.repo, "checkout", "-q", "human")
    gitops.check_changes(world.state)
    assert "conflict" not in rec
    assert ("rm", "db", "e-1", "needs-human") in world.labels
    assert gitops.held_change("db", "db-1.1", world.state) is None


def test_req104_unit_released_invalid_name_drops_integration(world, monkeypatch):
    bad = "db:openspec/changes/-x"
    rec = {"integration": True, "epic": "e-1", "blocked": "bad name", "tickets": {}}
    state = {"specs": {bad: rec}}
    monkeypatch.setattr("beads_orch.app.gitops.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.adapters.git.ops.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.gitops.all_dbs", lambda: ["db"])
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr(gitops, "labels", lambda i: [])
    heads = g(world.repo, "for-each-ref", "refs/heads")
    gitops.check_changes(state)
    assert "integration" not in rec and "blocked" not in rec
    assert ("rm", "db", "e-1", "needs-human") in world.labels
    assert len(world.notes) == 1  # the re-check notified once, then the release removed the label
    assert g(world.repo, "for-each-ref", "refs/heads") == heads
    assert world.rec.named("update-ref") == [] and world.rec.named("merge") == []
    assert gitops.ticket_base("db", {"id": "db-1.1"}, state) == "develop"


def test_edge_symlinked_change_worktree_is_refused_and_not_removed(world, tmp_path):
    advance_base(world)
    root = world.wt_root / "db"
    root.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    (root / "_change-feature-x").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="escapes"):
        _sync("db:openspec/changes/x", world.record)
    assert not world.rec.named("worktree")
    assert not world.rec.named("update-ref")
    assert (outside / "keep.txt").read_text() == "keep"
    assert world.notes == []


def test_req105_unit_member_merge_syncs_the_base_before_its_gate(world, monkeypatch):
    from beads_orch.app import pool

    advance_base(world)
    tip = g(world.repo, "rev-parse", "feature/x")
    g(world.repo, "checkout", "-q", "develop")
    g(world.repo, "branch", "-f", "feature/m", "feature/x")
    g(world.repo, "checkout", "-q", "feature/m")
    commit(world.repo, "m.py", "member\n")
    g(world.repo, "checkout", "-q", "human")
    wt = world.wt_root / "wt"
    g(world.repo, "worktree", "add", "-q", str(wt), "feature/m")
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    monkeypatch.setattr(gitops, "worktree", lambda db, i, st, base=None: (str(wt), "feature/m"))
    monkeypatch.setattr(gitops, "bd_close", lambda *a: None)
    seen: list[bool] = []

    def gate(*a, **k):
        # the gate runs on a branch that already contains the base
        seen.append(
            subprocess.run(
                ["git", "merge-base", "--is-ancestor", "develop", "HEAD"], cwd=wt
            ).returncode
            == 0
        )
        return True, "", "code"

    monkeypatch.setattr(gates, "run_gate", gate)
    p = pool.Pool()
    pool.install_pool(p)
    try:
        with p.claim({"target:db:feature/x"}, wait=False, stopping=lambda: False) as owned:
            assert owned
            assert gitops.ticket_worktree("db", {"id": "db-1.1"}, world.state) is None
            # the deferred dispatch merged nothing untested into the integration branch
            assert g(world.repo, "rev-parse", "feature/x") == tip
        assert gitops.do_merge("db", "db-1.1", world.state, "feature/x")[0] is True
    finally:
        pool.uninstall_pool()
    assert seen == [True]
    assert _sync("db:openspec/changes/x", world.record)[0] != "conflict"
    assert (
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", "develop", "feature/x"], cwd=world.repo
        ).returncode
        == 0
    )


def test_req612_done_change_not_movable(world):
    advance_base(world)
    tip = g(world.repo, "rev-parse", "feature/x")
    world.record["done"] = True  # the integration branch still exists
    assert not gitops.movable("db", "feature/x", world.state)
    with pytest.raises(ValueError, match="not movable"):
        _sync("db:openspec/changes/x", world.record)
    assert g(world.repo, "rev-parse", "feature/x") == tip
    assert world.rec.named("update-ref") == []


def test_req612_write_seen_by_the_guard(world, monkeypatch):
    advance_base(world)
    tip = g(world.repo, "rev-parse", "feature/x")
    key = "db:openspec/changes/x"
    s = {"specs": {key: world.record}}
    unit = change_repo(s).get("db", "openspec/changes/x")

    def finish_then_publish(real, *args, **kw):
        # the record is written done in this pass, after the base merge was built
        change_repo(s).put(unit.finished())
        return real.move_branch(*args, **kw)

    patch_vcs(monkeypatch, move_branch=finish_then_publish)
    assert gitops.sync_integration("db", unit, s) == ("retry", [])
    assert world.record["done"] is True
    assert g(world.repo, "rev-parse", "feature/x") == tip


def test_req105_unit_base_merge_runs_no_repo_hook_and_no_rerere(world):
    advance_base(world)
    marker = world.repo / "hook-ran"
    hook = world.repo / ".git" / "hooks" / "post-merge"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
    hook.chmod(0o755)
    g(world.repo, "checkout", "-q", "feature/x")
    commit(world.repo, "a.py", "feature\n")
    g(world.repo, "checkout", "-q", "human")
    assert _sync("db:openspec/changes/x", world.record)[0] == "merged"
    merges = [a for a, _ in world.rec.calls if "merge" in a]
    assert merges
    for args in merges:
        assert args[:4] == ("-c", "core.hooksPath=/dev/null", "-c", "rerere.enabled=false")
    assert not marker.exists()


# ------------------------------------------- beads-orch-t0ato: the base move syncs open changes


def _contains(w, branch="feature/x"):
    return (
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", "develop", branch], cwd=w.repo
        ).returncode
        == 0
    )


def test_sync_integration_follows_the_base_before_any_member_runs(world, monkeypatch):
    monkeypatch.setattr(gitops, "all_dbs", lambda: ["db"])
    logs: list[str] = []
    monkeypatch.setattr("beads_orch.app.gitops.log", logs.append)
    advance_base(world)
    assert not _contains(world)
    gitops.sync_open_changes(world.state)
    assert _contains(world)
    sha = g(world.repo, "rev-parse", "--short", "develop")
    assert logs == [f"db:openspec/changes/x: synced develop {sha}"]
    gitops.sync_open_changes(world.state)  # nothing left to sync, nothing logged again
    assert len(logs) == 1


def test_sync_integration_retries_a_branch_with_a_running_merge_on_a_later_pass(world, monkeypatch):
    from beads_orch.app import pool

    monkeypatch.setattr(gitops, "all_dbs", lambda: ["db"])
    advance_base(world)
    p = pool.Pool()
    pool.install_pool(p)
    try:
        tip = g(world.repo, "rev-parse", "feature/x")
        with p.claim({"target:db:feature/x"}, wait=False, stopping=lambda: False) as owned:
            assert owned
            gitops.sync_open_changes(world.state)
            assert g(world.repo, "rev-parse", "feature/x") == tip
        gitops.sync_open_changes(world.state)
        assert _contains(world)
    finally:
        pool.uninstall_pool()


# ------------------------------------------- beads-orch-t0ato.5: idle member worktrees each pass


@pytest.fixture
def members(world, monkeypatch):
    """A member worktree `db-1.1` on a branch from feature/x, with the loop pass patched."""
    monkeypatch.setattr(gitops, "all_dbs", lambda: ["db"])
    gitops._WT_LOGGED.clear()
    path, _ = gitops._worktree_of(world.state, "db", {"id": "db-1.1"}, "feature/x")
    return path


def test_idle_member_worktree_follows_a_branch_synced_by_another_path(world, members):
    advance_base(world)
    new = g(world.repo, "rev-parse", "develop")
    rec = gitops.change_repo(world.state).get("db", "openspec/changes/x")
    assert gitops.sync_integration("db", rec, world.state)[0] == "merged"  # as a dispatch would
    assert _contains(world)
    assert not (members / "b.py").exists()
    gitops.sync_open_changes(world.state)
    assert g(members, "merge-base", "--is-ancestor", new, "HEAD") == ""
    assert (members / "b.py").exists()


def test_dirty_member_worktree_is_untouched_and_logged_once(world, members, monkeypatch):
    (members / "README.md").write_text("my work\n")
    head = g(members, "rev-parse", "HEAD")
    advance_base(world)
    logs: list[str] = []
    monkeypatch.setattr("beads_orch.app.gitops.log", logs.append)
    gitops.sync_open_changes(world.state)
    gitops.sync_open_changes(world.state)
    assert (members / "README.md").read_text() == "my work\n"
    assert g(members, "rev-parse", "HEAD") == head
    assert len([x for x in logs if "not updated from feature/x" in x]) == 1


def test_member_whose_update_failed_is_updated_once_clean(world, members):
    (members / "README.md").write_text("my work\n")
    advance_base(world)
    gitops.sync_open_changes(world.state)
    assert not (members / "b.py").exists()
    g(members, "checkout", "--", "README.md")
    gitops.sync_open_changes(world.state)
    assert (members / "b.py").exists()
    assert members not in gitops._WT_LOGGED


def test_member_with_a_claimed_ticket_key_is_not_touched(world, members, monkeypatch):
    from beads_orch.app import pool

    advance_base(world)
    p = pool.Pool()
    pool.install_pool(p)
    try:
        head = g(members, "rev-parse", "HEAD")
        with p.claim({pool.ticket_key("db", "db-1.1")}, wait=False, stopping=lambda: False) as ok:
            assert ok
            gitops.sync_open_changes(world.state)
            assert g(members, "rev-parse", "HEAD") == head
            assert not (members / "b.py").exists()
        gitops.sync_open_changes(world.state)
        assert (members / "b.py").exists()
    finally:
        pool.uninstall_pool()


def test_member_with_a_running_review_is_not_touched(world, members, monkeypatch):
    from types import SimpleNamespace

    advance_base(world)
    gitops.ticket_repo(world.state).link_review("db", "db-9", "db-1.1")
    job = SimpleNamespace(tid="db-9", keys={"db:db-9"})
    monkeypatch.setattr(gitops.pool, "running_jobs", lambda: [job])
    head = g(members, "rev-parse", "HEAD")
    gitops.sync_open_changes(world.state)
    assert g(members, "rev-parse", "HEAD") == head
    assert not (members / "b.py").exists()
    monkeypatch.setattr(gitops.pool, "running_jobs", lambda: [])
    gitops.sync_open_changes(world.state)
    assert (members / "b.py").exists()


def test_approved_member_worktree_is_not_moved(world, members, monkeypatch):
    advance_base(world)
    head = g(members, "rev-parse", "HEAD")
    monkeypatch.setattr(gitops, "decided_tip", lambda s, db, tid: head)
    gitops.sync_open_changes(world.state)
    assert g(members, "rev-parse", "HEAD") == head
    assert not (members / "b.py").exists()


def test_symlinked_or_foreign_worktree_directory_is_not_updated(world, members):
    advance_base(world)
    root = members.parent
    (root / "db-1.2").symlink_to(world.repo)
    main_head = g(world.repo, "rev-parse", "HEAD")
    gitops.sync_open_changes(world.state)
    assert g(world.repo, "rev-parse", "HEAD") == main_head
