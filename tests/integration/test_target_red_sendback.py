"""A send-back whose failing tests also fail on the target spends no attempt (beads-orch-op5y)."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from beads_orch import gitops
from tests.e2e.test_flow import _state_ticket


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
    monkeypatch.setattr(gitops, "C", config)
    monkeypatch.setattr(gitops, "repo_path", lambda db: repo)
    monkeypatch.setattr(gitops, "base_of", lambda db: "develop")
    monkeypatch.setattr(gitops, "change_of", lambda db, tid, s: None)
    monkeypatch.setattr(gitops, "run_root", lambda: tmp_path / "run")
    return repo


def _findings(cmd, tests):
    return f"Acceptance gate failed ({cmd}). Failing tests: {tests}. Reproduce with: {cmd}.\ntail"


def _state(findings):
    return {
        "index": {},
        "tickets": {"db:t-1": {"history": [], "findings": findings, "attempts": 0}},
    }


@pytest.mark.parametrize(
    ("cmd", "tests"),
    [
        ("test -f bad.txt", "tests/other.py::test_a"),  # green on the target: the ticket's fault
        # the target gate fails, but through another test than the one named
        ('echo "FAILED tests/unrelated.py::test_b"; false', "tests/other.py::test_a"),
        ("test ! -f bad.txt", "own.txt::test_a"),  # the failing test lies in the ticket's files
    ],
)
def test_sendback_failure_not_target_debt_is_not_held(env, cmd, tests):
    s = _state(_findings(cmd, tests))
    assert gitops.target_red("db", {"id": "t-1"}, s, str(env)) is False
    assert "target_red" not in s["tickets"]["db:t-1"]


_RED = "test_command = 'echo \"FAILED tests/other.py::test_a\"; false'"


def _target_red_ticket(ws):
    """A ticket sent back by a merge gate whose failing test also fails on the target."""
    from tests.e2e.test_req_no_change import _approve_and_merge, _clear, _set_keys

    _set_keys(ws, _RED)
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "-d",
        "TEST: touch attempt-gate-ran",
        "-p",
        "1",
    )["id"]
    ws.orch("run", "--once")
    _approve_and_merge(ws, tid)
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert isinstance(st["sent_back"], dict)
    _clear(ws, "attempt-gate-ran")
    return tid


def test_sendback_target_red_spends_no_attempt_until_the_target_moves(workspace):
    from tests.e2e.test_req_no_change import _markers
    from tests.e2e.test_req_no_change_after_sendback import _commit_on_base

    ws = workspace()
    tid = _target_red_ticket(ws)
    for _ in range(2):  # the agent makes no change; the target stays red and unchanged
        out = ws.orch("run", "--once")
        st = _state_ticket(ws, "csaf-toolkit", tid)
        assert st["attempts"] == 0
        assert not any("no change after send-back" in h for h in st["history"])
        assert any(h.startswith("Target red:") for h in st["history"])
        issue = ws.issues("csaf-toolkit")[tid]
        assert issue["status"] == "open"
        assert "needs-human" not in issue["labels"]
        assert "too many failed attempts" not in out
        assert not _markers(ws, "attempt-gate-ran")
    assert "target red" in out
    _commit_on_base(ws)
    ws.orch("run", "--once")
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert "target_red" not in st
    assert _markers(ws, "attempt-gate-ran")  # dispatched again once the target moved
