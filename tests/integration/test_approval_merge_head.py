"""REQ-130 (a), (b): an automatic merge under "policy" merges only the decided head."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beads_orch.adapters.git import ops
from beads_orch.app import gate as gates
from beads_orch.app import gitops
from tests.integration.test_change_merge import env as change_env  # noqa: F401
from tests.integration.test_gitops import patch_vcs
from tests.integration.test_req_merge_mechanics import (  # noqa: F401
    commit,
    env,
    g,
    human_commit,
)

pytestmark = pytest.mark.component("git")


def side_commit(repo, branch, name):
    """Commit on `branch` without a working copy, as an agent in another worktree would."""
    old = g(repo, "rev-parse", f"refs/heads/{branch}")
    tree = g(repo, "rev-parse", old + "^{tree}")
    new = g(repo, "commit-tree", tree, "-p", old, "-m", name)
    g(repo, "update-ref", f"refs/heads/{branch}", new, old)
    return new


class Calls:
    def __init__(self):
        self.gates = 0
        self.merges = []


@pytest.fixture
def calls(monkeypatch):
    seen = Calls()
    real_gate = gates.run_gate

    def gate(*a, **k):
        seen.gates += 1
        return real_gate(*a, **k)

    def merge(real, branch, target, **kw):
        seen.merges.append(branch)
        return real.merge_into(branch, target, **kw)

    monkeypatch.setattr(gates, "run_gate", gate)
    patch_vcs(monkeypatch, merge_into=merge)
    return seen


def test_req130_a_decided_tip_merges(env, calls):  # noqa: F811
    assert gitops.do_merge("db", "t-1", env.s, decided=env.head) == (True, "", "")
    assert len(calls.merges) == 1 and calls.gates == 1


def test_req130_a_commit_after_the_decision_is_moved(env, calls):  # noqa: F811
    new = side_commit(env.repo, "feature/x", "late")
    ok, why, kind = gitops.do_merge("db", "t-1", env.s, decided=env.head)
    assert (ok, kind) == (False, "moved") and "decided again" in why
    assert calls.merges == [] and calls.gates == 0
    assert g(env.repo, "rev-parse", "refs/heads/feature/x") == new
    assert g(env.repo, "rev-parse", "refs/heads/develop") == env.old


def test_req130_a_base_moved_after_the_decision_merges(env, calls):  # noqa: F811
    human_commit(env.repo, "other")
    assert gitops.do_merge("db", "t-1", env.s, decided=env.head) == (True, "", "")
    assert len(calls.merges) == 1 and calls.gates == 1


def test_req130_a_empty_decision_never_matches(env, calls):  # noqa: F811
    ok, _, kind = gitops.do_merge("db", "t-1", env.s, decided="")
    assert (ok, kind) == (False, "moved")
    assert calls.merges == [] and calls.gates == 0


def test_req130_a_without_decision_merges_a_moved_branch(env, calls):  # noqa: F811
    side_commit(env.repo, "feature/x", "late")
    assert gitops.do_merge("db", "t-1", env.s) == (True, "", "")
    assert len(calls.merges) == 1


def test_req130_b_change_decided_tip_merges(change_env, calls):  # noqa: F811
    e = change_env
    tip = g(e.repo, "rev-parse", "refs/heads/feature/x")
    assert gitops.do_merge("db", "epic", e.s, decided=tip) == (True, "", "")
    assert len(calls.merges) == 1 and e.gates == [tip]


def test_req130_b_member_commit_after_the_decision_is_moved(change_env, calls):  # noqa: F811
    e = change_env
    tip = g(e.repo, "rev-parse", "refs/heads/feature/x")
    new = side_commit(e.repo, "feature/x", "late member")
    ok, why, kind = gitops.do_merge("db", "epic", e.s, decided=tip)
    assert (ok, kind) == (False, "moved") and "decided again" in why
    assert calls.merges == [] and e.gates == []
    assert g(e.repo, "rev-parse", "refs/heads/feature/x") == new
    assert "_change-" not in g(e.repo, "worktree", "list", "--porcelain")


def test_req130_b_base_moved_after_the_decision_merges(change_env, calls):  # noqa: F811
    e = change_env
    tip = g(e.repo, "rev-parse", "refs/heads/feature/x")
    side_commit(e.repo, "develop", "base moved")
    assert gitops.do_merge("db", "epic", e.s, decided=tip) == (True, "", "")
    assert len(calls.merges) == 1 and len(e.gates) == 1 and e.gates[0] != tip


@pytest.fixture
def dag(tmp_path):
    repo = tmp_path / "dag"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "develop")
    g(repo, "config", "user.name", "T")
    g(repo, "config", "user.email", "t@example.com")
    g(repo, "config", "commit.gpgsign", "false")
    root = commit(repo, "r", "r\n")
    g(repo, "checkout", "-qb", "topic")
    topic = commit(repo, "t", "t\n")
    g(repo, "checkout", "-q", "develop")
    base = commit(repo, "b", "b\n")
    g(repo, "checkout", "-qb", "side", root)
    commit(repo, "s", "s\n")
    g(repo, "checkout", "-q", "develop")
    g(repo, "checkout", "-qb", "merged", "topic")
    g(repo, "merge", "-q", "--no-edit", "develop")
    merged = g(repo, "rev-parse", "HEAD")
    g(repo, "checkout", "-qb", "foreign", "topic")
    g(repo, "merge", "-q", "--no-edit", "side")
    foreign = g(repo, "rev-parse", "HEAD")
    g(repo, "checkout", "-qb", "octo", "topic")
    g(repo, "merge", "-q", "--no-edit", "develop", "side")
    octo = g(repo, "rev-parse", "HEAD")
    g(repo, "checkout", "-q", "develop")
    return Path(repo), dict(
        root=root, topic=topic, base=base, merged=merged, foreign=foreign, octo=octo
    )


def test_base_merge_on_accepts_a_merge_of_the_base_on_an_accepted_head(dag):
    repo, c = dag
    assert ops._base_merge_on(str(repo), c["merged"], {c["topic"]}, "develop") is True


def test_base_merge_on_rejects_other_shapes(dag):
    repo, c = dag
    rp = str(repo)
    assert ops._base_merge_on(rp, c["topic"], {c["root"]}, "develop") is False  # one parent
    assert ops._base_merge_on(rp, c["octo"], {c["topic"]}, "develop") is False  # octopus
    assert ops._base_merge_on(rp, c["foreign"], {c["topic"]}, "develop") is False  # p2 off base
    assert ops._base_merge_on(rp, c["merged"], {c["base"]}, "develop") is False  # p1 unknown
    assert ops._base_merge_on(rp, "not-a-commit", {c["topic"]}, "develop") is False


def test_base_merge_on_fails_closed_on_git_errors(dag, monkeypatch):
    repo, c = dag

    def boom(*a, **k):
        raise subprocess.SubprocessError("x")

    monkeypatch.setattr("beads_orch.app.gitops.git", boom)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", boom)
    monkeypatch.setattr("beads_orch.app.gitops.git", boom)
    assert ops._base_merge_on(str(repo), c["merged"], {c["topic"]}, "develop") is False


def test_decided_tip_reads_the_stored_fingerprint(monkeypatch):
    entry = {"fingerprint": {"tip": "ab" * 20, "config": "0" * 16}}
    monkeypatch.setattr(gitops.approval, "stored", lambda s, db, tid: entry)
    assert gitops.decided_tip({}, "db", "t") == "ab" * 20
    monkeypatch.setattr(gitops.approval, "stored", lambda s, db, tid: None)
    assert gitops.decided_tip({}, "db", "t") == ""
    monkeypatch.setattr(gitops.approval, "stored", lambda s, db, tid: {"fingerprint": {"tip": 1}})
    assert gitops.decided_tip({}, "db", "t") == ""
