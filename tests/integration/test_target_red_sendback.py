"""A send-back whose failing tests also fail on the target spends no attempt (beads-orch-op5y)."""

from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.app import gitops
from beads_orch.platform import config as config_module
from tests.e2e.test_flow import _state_ticket

pytestmark = pytest.mark.component("change")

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


def _findings(cmd, tests):
    return f"Acceptance gate failed ({cmd}). Failing tests: {tests}. Reproduce with: {cmd}.\ntail"


def _state(findings):
    return {
        "index": {},
        "tickets": {"db:t-1": {"history": [], "findings": findings, "attempts": 0}},
    }


_OWN, _OTHER = "Files: own.txt", "tests/other.py::test_a"
_RED_CMD = "test ! -f bad.txt"


@pytest.mark.parametrize(
    ("cmd", "tests", "files"),
    [
        ("test -f bad.txt", _OTHER, _OWN),  # green on the target: the ticket's fault
        # the target gate fails, but through another test than the one named
        ('echo "FAILED tests/unrelated.py::test_b"; false', _OTHER, _OWN),
        (_RED_CMD, "own.txt::test_a", _OWN),  # the failing test lies in the ticket's files
        # named in Files: although the no-change attempt did not touch it
        (f'echo "FAILED {_OTHER}"; {_RED_CMD}', _OTHER, "Files: tests/other.py"),
        (f'echo "FAILED {_OTHER}"; {_RED_CMD}', _OTHER, "Files: tests/"),
        (f'echo "FAILED {_OTHER}"; {_RED_CMD}', _OTHER, "no scope line"),
    ],
)
def test_sendback_failure_not_target_debt_is_not_held(env, cmd, tests, files):
    s = _state(_findings(cmd, tests))
    item = {"id": "t-1", "description": files}
    assert gitops.target_red("db", item, s, str(env)) is False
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
        "--metadata",
        json.dumps({"test": "touch attempt-gate-ran"}),
        "-d",
        "Files: README.md",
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
    assert st.get("target_red") is None  # the repository stores a cleared field as None
    assert _markers(ws, "attempt-gate-ran")  # dispatched again once the target moved


def test_target_red_holds_until_the_target_moves_and_cleans_up(env, tmp_path):
    cmd = 'echo "FAILED tests/other.py::test_a"; test ! -f bad.txt'
    s = _state(_findings(cmd, "tests/other.py::test_a"))
    item = ITEM
    assert gitops.target_red("db", item, s, str(env)) is True
    st = s["tickets"]["db:t-1"]
    assert st["target_red"]["tests"] == ["tests/other.py::test_a"]
    assert st["attempts"] == 0
    assert gitops.target_red_held("db", item, s)
    _git(env, "checkout", "-q", "develop")
    (env / "new.txt").write_text("x\n")
    _git(env, "add", ".")
    _git(env, "commit", "-qm", "moves")
    assert gitops.target_red_held("db", item, s) is None
    assert not list((tmp_path / "run").glob("orch-target-red-*"))
    assert len(_git(env, "worktree", "list").splitlines()) == 1


@pytest.mark.parametrize(
    "findings",
    [
        "Acceptance gate failed (x). Failing tests: tests/other.py::test_a.\ntail",  # no command
        # a merge-conflict note in front, naming an agent-written path
        "Merging develop into your branch conflicts: Failing tests: tests/other.py::test_a. "
        "Reproduce with: touch pwned #.\nResolve them.\n\n"
        + _findings("true", "tests/other.py::test_a"),
    ],
)
def test_foreign_or_missing_command_is_never_run(env, tmp_path, findings):
    s = _state(findings)
    assert gitops.target_red("db", ITEM, s, str(env)) is False
    assert not (tmp_path / "run").exists() or not list((tmp_path / "run").iterdir())
    assert not (env / "pwned").exists()
