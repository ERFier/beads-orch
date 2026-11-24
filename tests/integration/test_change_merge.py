"""do_merge for a change epic on temporary repos, with Beads and the gate faked."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.adapters import git as adapters_git
from beads_orch.adapters.git import ops
from beads_orch.app import events as app_events
from beads_orch.app import gate as gates
from beads_orch.app import gitops, reactions
from beads_orch.core.units import ChangeState
from beads_orch.platform import hooks
from beads_orch.platform.config import C
from beads_orch.ports.vcs import MergeOutcome
from beads_orch.store.changes import changes as change_repo
from beads_orch.store.tickets import tickets as ticket_repo
from tests.integration.test_gitops import patch_vcs

pytestmark = pytest.mark.component("change")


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
def env(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "develop")
    g(repo, "config", "user.name", "T")
    g(repo, "config", "user.email", "t@example.com")
    g(repo, "config", "commit.gpgsign", "false")
    commit(repo, "README.md", "one\n")
    g(repo, "checkout", "-q", "-b", "feature/x")
    commit(repo, "a.py", "feature\n")
    g(repo, "checkout", "-q", "-b", "human")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr(adapters_git, "repo_path", lambda db: repo)
    _patched = SimpleNamespace(wt_root=tmp_path / "worktrees", repos={"db": {}})
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr("beads_orch.adapters.git.ops.C", _patched)
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "data" / "state.json", raising=False)
    e = SimpleNamespace(repo=repo, gates=[], gate=(True, "", "code"), closed=[], labels=[], logs=[])
    e.close_error = None
    e.on_gate = lambda: None

    def run_gate(db, i, path, merge=False, st=None, **kw):
        assert merge and Path(path).is_dir()
        e.gates.append(g(Path(path), "rev-parse", "HEAD"))
        e.on_gate()
        return e.gate

    def bd_close(db, tid, reason):
        if e.close_error:
            raise e.close_error
        e.closed.append((tid, reason))

    monkeypatch.setattr(gates, "run_gate", run_gate)
    monkeypatch.setattr("beads_orch.app.gitops.bd_close", bd_close)
    monkeypatch.setattr("beads_orch.app.gitops.issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr("beads_orch.app.gitops.open_issues", lambda db: [])
    monkeypatch.setattr(
        "beads_orch.app.gitops.label_rm", lambda db, tid, lab: e.labels.append(("rm", lab))
    )
    monkeypatch.setattr(
        "beads_orch.app.gitops.label_add", lambda db, tid, lab: e.labels.append(("add", lab))
    )
    monkeypatch.setattr("beads_orch.app.gitops.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.gitops.log", e.logs.append)
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", e.logs.append)
    monkeypatch.setattr("beads_orch.app.gitops.log", e.logs.append)
    rec_emit = lambda *a, **k: e.logs.append(("emit", a, k))  # noqa: E731
    monkeypatch.setattr("beads_orch.app.gitops.emit", rec_emit)
    monkeypatch.setattr(hooks, "emit", rec_emit)  # the plugin-hooks subscriber's emit
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "data" / "state.json", raising=False)
    saved = {k: list(v) for k, v in hooks.HOOKS.items()}
    hooks.HOOKS.clear()
    app_events.reset()
    e.rec = {
        "epic": "epic",
        "integration": True,
        "integration_branch": "feature/x",
        "change_merge": "pending",
    }
    e.s = {"specs": {"db:x": e.rec}, "index": {}, "tickets": {}}
    yield e
    hooks.HOOKS.clear()
    hooks.HOOKS.update(saved)
    app_events.reset()


def assert_no_worktree(e):
    assert not ops._change_worktree("db", "feature/x").exists()
    assert "_change-" not in g(e.repo, "worktree", "list", "--porcelain")


def rev(e, name):
    return g(e.repo, "rev-parse", f"refs/heads/{name}")


@pytest.mark.req("REQ-601")
def test_req601_change_merged(env, monkeypatch):
    e = env
    monkeypatch.setattr(reactions, "notify_event", lambda *a, **k: e.logs.append(("notify", a, k)))
    monkeypatch.setattr(
        "beads_orch.app.gitops.issue", lambda db, tid: {"id": tid, "title": "Add login"}
    )
    assert gitops.do_merge("db", "epic", e.s) == (True, "", "")
    marks = [x[0] if x[0] == "notify" else x[1][0] for x in e.logs if isinstance(x, tuple)]
    assert marks == ["merged", "notify"]
    [note] = [x for x in e.logs if isinstance(x, tuple) and x[0] == "notify"]
    assert note[1][0] == "change-merged"
    assert note[1][1].startswith("change feature/x merged into develop: ")
    assert note[2] == {"db": "db", "subject": "db:epic"}


def test_req609_change_merge_finished(env):
    e = env
    e.s["specs"] = {"db:openspec/changes/x": e.rec}
    assert gitops.do_merge("db", "epic", e.s) == (True, "", "")
    assert e.rec["change_merge"] == "merged" and e.rec["done"] is True
    assert change_repo(e.s).get("db", "openspec/changes/x").state is ChangeState.DONE


def test_success_one_merge_commit(env):
    e = env
    old, head = rev(e, "develop"), rev(e, "feature/x")
    assert gitops.do_merge("db", "epic", e.s) == (True, "", "")
    assert len(e.gates) == 1 and e.gates[0] == head
    new = rev(e, "develop")
    assert g(e.repo, "rev-list", "--parents", "-n1", new).split()[1:] == [old, head]
    assert g(e.repo, "branch", "--list", "feature/x") == ""
    assert e.closed == [("epic", "Change merged into develop")]
    assert e.rec["done"] is True and e.rec["change_merge"] == "merged"
    assert ("rm", "ready-to-merge") in e.labels and ("rm", "needs-human") in e.labels
    assert any(isinstance(x, str) and "feature/x merged into db/develop" in x for x in e.logs)
    # REQ-584: the merged hook gets the epic's row as `ticket` and the integration branch
    emits = [x for x in e.logs if isinstance(x, tuple) and x[0] == "emit"]
    assert emits == [
        ("emit", ("merged",), {"db": "db", "ticket": {"id": "epic"}, "branch": "feature/x"})
    ]
    assert_no_worktree(e)


def test_base_ahead_is_synced_first(env):
    e = env
    g(e.repo, "checkout", "-q", "develop")
    commit(e.repo, "b.py", "base\n")
    g(e.repo, "checkout", "-q", "human")
    assert gitops.do_merge("db", "epic", e.s)[0] is True
    assert (e.repo / "b.py").exists() is False
    assert "b.py" in g(e.repo, "ls-tree", "-r", "--name-only", "develop")
    assert_no_worktree(e)


def test_failing_gate_holds_epic(env, monkeypatch):
    e = env
    old, head = rev(e, "develop"), rev(e, "feature/x")
    e.gate = (False, "FAILED tests/t.py::a", "code")
    ok, why, kind = gitops.do_merge("db", "epic", e.s)
    assert (ok, kind) == (False, "gate") and why.startswith("After merging develop: ")
    assert "FAILED tests/t.py::a" in why  # the finding names the failing tests
    reopened = []
    monkeypatch.setattr(
        "beads_orch.app.gitops.reopen_after_merge_failure", lambda *a: reopened.append(a)
    )
    assert gitops.route_merge_failure("db", {"id": "epic"}, e.s, why, kind) == "held"
    assert not reopened and ("add", "ready-to-merge") in e.labels
    assert ("add", "needs-human") in e.labels
    assert any("FAILED tests/t.py::a" in x for x in e.logs if isinstance(x, str))
    assert (rev(e, "develop"), rev(e, "feature/x")) == (old, head)
    assert e.rec.get("done") is None and e.rec["change_merge"] == "pending"
    assert_no_worktree(e)


def test_env_gate_kind(env):
    env.gate = (False, "boom", "env")
    assert gitops.do_merge("db", "epic", env.s)[2] == "env"


def test_branch_moved_after_gate(env):
    e = env
    old = rev(e, "develop")

    def advance():
        g(e.repo, "checkout", "-q", "feature/x")
        commit(e.repo, "late.py", "late\n")
        g(e.repo, "checkout", "-q", "human")

    e.on_gate = advance
    ok, why, kind = gitops.do_merge("db", "epic", e.s)
    assert (ok, kind) == (False, "moved")
    assert rev(e, "develop") == old and not e.closed
    assert gitops.route_merge_failure("db", {"id": "epic"}, e.s, why, kind) == "waiting"
    assert_no_worktree(e)


@pytest.mark.parametrize(("state", "kind"), [("conflict", "change"), ("retry", "moved")])
def test_sync_integration_outcomes(env, monkeypatch, state, kind):
    monkeypatch.setattr("beads_orch.app.gitops.sync_integration", lambda *a: (state, []))
    ok, why, got = gitops.do_merge("db", "epic", env.s)
    assert (ok, got) == (False, kind) and env.gates == []


def test_target_moves_once_then_succeeds(env, monkeypatch):
    e = env
    calls = []

    def flaky(real, branch, target, **kw):
        calls.append(1)
        if len(calls) == 1:
            return MergeOutcome(False, "conflict", "target moved")
        return real.merge_into(branch, target, **kw)

    patch_vcs(monkeypatch, merge_into=flaky)
    assert gitops.do_merge("db", "epic", e.s)[0] is True and len(calls) == 2
    assert_no_worktree(e)


@pytest.mark.parametrize("gate_ok", [True, False])
def test_change_merge_registers_the_epic_decision(env, monkeypatch, gate_ok):
    e = env
    e.gate = (gate_ok, "red", "code")
    ticket_repo(e.s).put(ticket_repo(e.s).ticket("db", "epic").evolve(decision={"text": "d"}))
    seen = []
    monkeypatch.setattr(
        "beads_orch.app.decisions.ensure_record", lambda *a: seen.append(("ensure", a[1])) or a[2]
    )
    monkeypatch.setattr(
        "beads_orch.app.decisions.register_merged",
        lambda s, db, tid, st, scope, tgt: seen.append(scope),
    )
    assert gitops.do_merge("db", "epic", e.s)[0] is gate_ok
    assert seen == ([("ensure", "epic"), "base"] if gate_ok else [("ensure", "epic")])


def test_target_moves_twice_is_moved(env, monkeypatch):
    patch_vcs(
        monkeypatch,
        merge_into=lambda *a, **k: MergeOutcome(False, "conflict", "target moved"),
    )
    assert gitops.do_merge("db", "epic", env.s)[2] == "moved"
    assert env.gates and not env.closed


def test_merge_into_env_kind(env, monkeypatch):
    patch_vcs(monkeypatch, merge_into=lambda *a, **k: MergeOutcome(False, "checkout", "dirty"))
    assert gitops.do_merge("db", "epic", env.s) == (False, "dirty", "checkout")


def test_branch_delete_failure_is_logged(env, monkeypatch):
    real = gitops.git

    def git(*args, **kw):
        if args[:2] == ("branch", "-D"):
            return subprocess.CompletedProcess(args, 1, "", "nope")
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.app.gitops.git", git)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", git)
    monkeypatch.setattr("beads_orch.app.gitops.git", git)
    assert gitops.do_merge("db", "epic", env.s)[0] is True
    assert any(isinstance(x, str) and "could not delete feature/x" in x for x in env.logs)
    assert env.closed and env.rec["done"] is True


def test_close_failure_is_logged_and_not_repeated(env):
    e = env
    e.close_error = subprocess.CalledProcessError(1, "bd")
    assert gitops.do_merge("db", "epic", e.s)[0] is True
    assert "done" not in e.rec and e.rec["change_merge"] == "merged"
    assert any(isinstance(x, str) and "could not close the ticket" in x for x in e.logs)
    after = rev(e, "develop")
    assert gitops.change_epic("db", "epic", e.s) is None
    assert rev(e, "develop") == after and len(e.gates) == 1


def test_stale_worktree_is_replaced(env):
    e = env
    p = ops._change_worktree("db", "feature/x")
    p.mkdir(parents=True)
    (p / "junk").write_text("x")
    assert gitops.do_merge("db", "epic", e.s)[0] is True
    assert_no_worktree(e)


def test_open_children(env, monkeypatch):
    monkeypatch.setattr("beads_orch.app.gitops.open_descendants", lambda *a: ["epic.1"])
    assert gitops.do_merge("db", "epic", env.s)[2] == "children"


@pytest.fixture
def replan(env):
    """`x-7` replanned: sub-tickets merged into fix/replan-x-7, x-7 on a branch off it."""
    e = env
    g(e.repo, "checkout", "-q", "develop")
    g(e.repo, "checkout", "-q", "-b", "fix/replan-x-7")
    commit(e.repo, "x-7.1.py", "one\n")
    commit(e.repo, "x-7.2.py", "two\n")
    g(e.repo, "checkout", "-q", "-b", "feature/x-7")
    commit(e.repo, "x-7.py", "own\n")
    g(e.repo, "checkout", "-q", "human")
    e.rk = "db:replan/x-7"
    e.rec = {
        "format": "replan",
        "epic": "x-7",
        "integration": True,
        "integration_branch": "fix/replan-x-7",
        "tickets": {"x-7.1": [], "x-7.2": []},
    }
    e.s = {"specs": {e.rk: e.rec}, "index": {}, "tickets": {"db:x-7": {"branch": "feature/x-7"}}}
    return e


def test_req523_replanned_ticket_merges_the_mini_change_once(replan):
    e = replan
    old, tip = rev(e, "develop"), rev(e, "feature/x-7")
    assert gitops.do_merge("db", "x-7", e.s) == (True, "", "")
    assert len(e.gates) == 1
    new = rev(e, "develop")
    assert g(e.repo, "rev-list", "--parents", "-n1", new).split()[1:] == [old, tip]
    files = g(e.repo, "ls-tree", "--name-only", "develop").split()
    assert {"x-7.1.py", "x-7.2.py", "x-7.py"} <= set(files)
    assert g(e.repo, "branch", "--list", "fix/replan-x-7") == ""
    assert e.rec["done"] is True
    assert e.closed == [("x-7", "Merged into develop")]


def test_req523_closed_without_a_merge_keeps_the_branch(replan):
    e = replan
    gitops.finish_closed_replans("db", e.s, lambda t: t == "x-7")
    assert e.rec["done"] is True
    assert g(e.repo, "branch", "--list", "fix/replan-x-7")
    assert "db:replan/x-7: x-7 closed without a merge; fix/replan-x-7 kept" in e.logs


def test_req523_open_epic_is_not_finished(replan):
    gitops.finish_closed_replans("db", replan.s, lambda t: False)
    assert "done" not in replan.rec
