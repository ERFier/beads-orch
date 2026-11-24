"""Edge and security cases of the target-red hold (beads-orch-op5y.6)."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.app import gitops
from beads_orch.app.loop import order
from beads_orch.platform import config as config_module
from beads_orch.services import gate as gate_policy

pytestmark = pytest.mark.component("change")

RED = 'echo "FAILED tests/other.py::test_a"; test ! -f bad.txt'
NAMED = "tests/other.py::test_a"
ITEM = {"id": "t-1", "description": "Files: own.txt"}


def _git(path, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@e", "-c", "commit.gpgsign=false", *args],
        cwd=path,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "develop")
    (repo / "bad.txt").write_text("target is red\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    _git(repo, "checkout", "-qb", "feature/t-1")
    (repo / "own.txt").write_text("ticket change\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "ticket")
    config = SimpleNamespace(
        wt_root=tmp_path / "wt",
        repos={"db": {"base_branch": "develop"}},
        general={},
        gate_shell=["bash", "-c"],
        tmp_root=None,
    )
    monkeypatch.setattr("beads_orch.app.gitops.C", config)
    monkeypatch.setattr("beads_orch.adapters.git.ops.C", config)
    monkeypatch.setattr("beads_orch.app.gitops.C", config)
    monkeypatch.setattr(gate_adapter, "C", config)
    # gatebackends reads config.C, the real object
    monkeypatch.setattr(config_module.C, "gate_shell", config.gate_shell, raising=False)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr(gitops, "change_of", lambda db, tid, s, held=False: None)
    monkeypatch.setattr(gate_adapter, "run_root", lambda: tmp_path / "run")
    return repo


def _findings(cmd, tests, head="Acceptance gate failed"):
    return f"{head} ({cmd}). Failing tests: {tests}. Reproduce with: {cmd}.\ntail"


def _state(findings):
    return {
        "index": {},
        "tickets": {"db:t-1": {"history": [], "findings": findings, "attempts": 0}},
    }


def _no_run(env, monkeypatch, findings):
    """target_red returns False and never hands any command to run_command."""
    calls: list[str] = []

    def spy(db, wt, cmd, *a, **k):
        calls.append(cmd)
        raise RuntimeError("must not run")

    monkeypatch.setattr(gate_adapter, "run_command", spy)
    s = _state(findings)
    assert gitops.target_red("db", ITEM, s, str(env)) is False
    assert calls == []
    assert "target_red" not in s["tickets"]["db:t-1"]


@pytest.mark.parametrize(
    "findings",
    [
        # a backend replay is never re-run
        _findings("orch gate run touch\\ pwned", NAMED),
        # no ".\n" terminator: the command is not delimited by orch's own text
        f"Acceptance gate failed ({RED}). Failing tests: {NAMED}. Reproduce with: {RED}",
        f"Acceptance gate failed ({RED}). Failing tests: {NAMED}. Reproduce with: {RED}; touch pwned",
        # the finding does not start with orch's own head
        "Reviewer says: " + _findings(RED, NAMED),
        # head names another command than the one after "Reproduce with:"
        f"Acceptance gate failed (true). Failing tests: {NAMED}. Reproduce with: touch pwned.\n",
    ],
)
def test_only_orchs_own_reproduce_command_is_run(env, monkeypatch, findings):
    assert gitops._reproduce_command(findings) is None
    _no_run(env, monkeypatch, findings)


@pytest.mark.parametrize(
    "bad", ["-rf", "--help", "tests/a.py::t;touch pwned", "a b", "tests/$(id).py", "x`id`", ""]
)
def test_unsafe_failing_ids_are_ignored(env, monkeypatch, bad):
    assert gate_policy.finding_test_ids(_findings(RED, bad)) == []
    _no_run(env, monkeypatch, _findings(RED, bad))


def test_unsafe_ids_are_dropped_but_a_safe_one_still_has_to_fail(env):
    ids = f"-x, {NAMED}, a;b"
    assert gate_policy.finding_test_ids(_findings(RED, ids)) == [NAMED]
    s = _state(_findings(RED, ids))
    assert gitops.target_red("db", ITEM, s, str(env)) is True
    assert s["tickets"]["db:t-1"]["target_red"]["tests"] == [NAMED]


@pytest.mark.parametrize("exc", [OSError("boom"), subprocess.TimeoutExpired("x", 1)])
def test_worktree_is_removed_when_the_run_raises(env, tmp_path, monkeypatch, exc):
    before = _git(env, "worktree", "list")

    def boom(*a, **k):
        raise exc

    monkeypatch.setattr(gate_adapter, "run_command", boom)
    s = _state(_findings(RED, NAMED))
    assert gitops.target_red("db", ITEM, s, str(env)) is False
    assert "target_red" not in s["tickets"]["db:t-1"]
    assert not list((tmp_path / "run").glob("orch-target-red-*"))
    assert _git(env, "worktree", "list") == before


def test_target_ref_is_unchanged_by_the_check(env):
    before = _git(env, "rev-parse", "refs/heads/develop")
    branches = _git(env, "branch", "--list")
    s = _state(_findings(RED, NAMED))
    assert gitops.target_red("db", ITEM, s, str(env)) is True
    assert _git(env, "rev-parse", "refs/heads/develop") == before
    assert _git(env, "branch", "--list") == branches
    assert _git(env, "status", "--porcelain") == ""


def test_target_red_for_other_tests_is_not_held(env):
    cmd = 'echo "FAILED tests/unrelated.py::test_b"; test ! -f bad.txt'
    s = _state(_findings(cmd, NAMED))
    assert gitops.target_red("db", ITEM, s, str(env)) is False
    assert "target_red" not in s["tickets"]["db:t-1"]


def test_target_red_must_cover_every_named_test(env):
    s = _state(_findings(RED, f"{NAMED}, tests/other.py::test_missing"))
    assert gitops.target_red("db", ITEM, s, str(env)) is False


def test_dispatchable_skips_a_held_ticket_and_dispatches_it_after_the_target_moves(
    env, monkeypatch
):
    from beads_orch.platform.config import C

    monkeypatch.setattr(C, "roles", {"r": {"level": "repo", "kind": "work"}}, raising=False)
    monkeypatch.setattr(C, "general", {"wip_limit": 1}, raising=False)
    monkeypatch.setattr("beads_orch.app.loop.order.level_of", lambda db: "repo")
    monkeypatch.setattr("beads_orch.app.loop.order.role_of", lambda i: "r")
    monkeypatch.setattr("beads_orch.app.loop.recovery.role_of", lambda i: "r")
    monkeypatch.setattr("beads_orch.app.loop.order.is_epic", lambda i: False)
    monkeypatch.setattr(
        "beads_orch.app.loop.order.held_change", lambda db, tid, s, held=False: None
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.held_change", lambda db, tid, s, held=False: None
    )
    monkeypatch.setattr("beads_orch.app.loop.order.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.run.log", lambda m: None)
    _patched = {}
    monkeypatch.setattr("beads_orch.app.loop.common._HELD", _patched)
    monkeypatch.setattr("beads_orch.app.loop.order._HELD", _patched)
    _patched = {}
    monkeypatch.setattr("beads_orch.app.loop.common._CHANGE_HELD", _patched)
    monkeypatch.setattr("beads_orch.app.loop.order._CHANGE_HELD", _patched)
    _patched = {}
    monkeypatch.setattr("beads_orch.app.loop.common._WAITING", _patched)
    monkeypatch.setattr("beads_orch.app.loop.order._WAITING", _patched)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping._WAITING", _patched)
    _patched = {}
    monkeypatch.setattr("beads_orch.app.loop.common._TARGET_RED", _patched)
    monkeypatch.setattr("beads_orch.app.loop.order._TARGET_RED", _patched)
    monkeypatch.setattr(order, "_WIP", None)
    monkeypatch.setattr("beads_orch.app.loop.order.open_issues", lambda db: [])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.open_issues", lambda db: [])
    monkeypatch.setattr("beads_orch.app.loop.recovery.open_issues", lambda db: [])
    monkeypatch.setattr("beads_orch.app.loop.merges.open_issues", lambda db: [])
    s = _state(_findings(RED, NAMED))
    assert gitops.target_red("db", ITEM, s, str(env)) is True
    rows = [{"id": "t-1", "status": "open", "labels": [], "issue_type": "task"}]

    def dispatch(skipped):
        return order.dispatchable(
            "db", rows, frozenset(), None, s, lambda: [], quiet=True, skipped=skipped
        )

    skipped: list[tuple[str, str, str]] = []
    assert dispatch(skipped) == []
    assert [(t, r) for t, r, _ in skipped] == [("t-1", "target-red")]
    assert skipped[0][2].startswith("develop still red at ")

    _git(env, "checkout", "-q", "develop")
    (env / "new.txt").write_text("x\n")
    _git(env, "add", ".")
    _git(env, "commit", "-qm", "moves")
    skipped = []
    assert [c.issue["id"] for c in dispatch(skipped)] == ["t-1"]
    assert skipped == []
