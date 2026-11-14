"""Gate scope (ADR-0028 Decisions 1 and 3): which command a merge gate runs, on temporary repos.

The gate commands are real shell commands that append to a marker file, so a test sees which
command ran and whether the gate was reused.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.adapters import git as adapters_git
from beads_orch.app import gate as gates
from beads_orch.app import gitops
from beads_orch.app.gitops import C
from beads_orch.services import gate as gate_policy
from beads_orch.store.tickets import tickets as ticket_repo

ISSUE_DESC = "TEST: echo line >> $MARK"


def g(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo, name, text):
    (repo / name).write_text(text)
    g(repo, "add", name)
    g(repo, "commit", "-qm", name)


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "develop")
    g(repo, "config", "user.name", "T")
    g(repo, "config", "user.email", "t@example.com")
    g(repo, "config", "commit.gpgsign", "false")
    commit(repo, "README.md", "one\n")
    g(repo, "branch", "feature/x")  # the integration branch
    g(repo, "checkout", "-q", "-b", "feature/t1", "feature/x")
    commit(repo, "t1.py", "ticket\n")
    g(repo, "checkout", "-q", "-b", "feature/t2", "develop")
    commit(repo, "t2.py", "ticket\n")
    g(repo, "checkout", "-q", "-b", "human", "develop")
    marker = tmp_path / "marker"
    cmds = {"test_command": f"echo full >> {marker}", "integration_test_command": ""}
    monkeypatch.setattr(C, "repos", {"db": cmds}, raising=False)
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {"journal": False}, raising=False)
    monkeypatch.setattr(C, "wt_root", tmp_path / "wt", raising=False)
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "data" / "state.json", raising=False)
    monkeypatch.setenv("MARK", str(marker))
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr(adapters_git, "repo_path", lambda db: repo)
    monkeypatch.setattr(
        "beads_orch.adapters.git.ops.wt_path", lambda db, tid: tmp_path / "wt" / db / tid
    )
    monkeypatch.setattr("beads_orch.app.gitops.wt_path", lambda db, tid: tmp_path / "wt" / db / tid)
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    monkeypatch.setattr(
        gitops, "issue", lambda db, tid: {"id": tid, "labels": [], "description": ""}
    )
    monkeypatch.setattr(gitops, "emit", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "notify_event", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "bd_close", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "label_add", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "label_rm", lambda *a, **k: None)
    rec = {
        "epic": "epic",
        "integration": True,
        "integration_branch": "feature/x",
        "tickets": {"t1": []},
        "change_merge": "pending",
    }
    s = {"specs": {"db:x": rec}, "index": {}, "tickets": {}, "reviews": {}, "wps": {}}
    ticket_repo(s).put(ticket_repo(s).ticket("db", "t1").evolve(branch="feature/t1"))
    ticket_repo(s).put(ticket_repo(s).ticket("db", "t2").evolve(branch="feature/t2"))
    return SimpleNamespace(repo=repo, marker=marker, cmds=cmds, s=s, rec=rec, wt=tmp_path / "wt")


def ran(e):
    return e.marker.read_text().split() if e.marker.exists() else []


def merge_ticket(e, tid, target):
    ok, why, kind = gitops.do_merge("db", tid, e.s, target)
    assert ok, (why, kind)


@pytest.mark.req("REQ-169")
def test_member_of_integration_change_runs_integration_command(env):
    env.cmds["integration_test_command"] = f"echo integration >> {env.marker}"
    merge_ticket(env, "t1", "feature/x")
    assert ran(env) == ["integration"]


@pytest.mark.req("REQ-169")
def test_standalone_ticket_runs_test_command(env):
    env.cmds["integration_test_command"] = f"echo integration >> {env.marker}"
    merge_ticket(env, "t2", "develop")
    assert ran(env) == ["full"]


@pytest.mark.req("REQ-169")
def test_member_of_change_without_integration_branch_runs_test_command(env):
    env.cmds["integration_test_command"] = f"echo integration >> {env.marker}"
    env.rec["integration"] = False
    merge_ticket(env, "t2", "develop")
    assert ran(env) == ["full"]


@pytest.mark.req("REQ-169")
def test_member_merging_into_base_runs_test_command(env, monkeypatch):
    env.cmds["integration_test_command"] = f"echo integration >> {env.marker}"
    seen = []
    real = gates.run_gate

    def spy(*a, **k):
        seen.append(k)
        return real(*a, **k)

    monkeypatch.setattr(gates, "run_gate", spy)
    env.rec["tickets"]["t2"] = {}
    merge_ticket(env, "t2", "develop")
    assert ran(env) == ["full"]
    assert seen[0]["scope"] == "full" and seen[0]["changed_base"] == "refs/heads/develop"


@pytest.mark.req("REQ-169")
@pytest.mark.parametrize("value", [None, ""])
def test_empty_integration_command_means_test_command(env, value):
    if value is None:
        del env.cmds["integration_test_command"]
    merge_ticket(env, "t1", "feature/x")
    assert ran(env) == ["full"]


@pytest.mark.req("REQ-169")
def test_both_commands_empty_falls_back_to_test_line(env):
    env.cmds["test_command"] = ""
    i = {"description": ISSUE_DESC}
    assert gates.test_cmd(i, "db", merge=True, scope="integration") == "echo line >> $MARK"
    assert gates.test_cmd(i, "db", merge=True) == "echo line >> $MARK"


@pytest.mark.req("REQ-169")
def test_scope_command_precedence_and_attempt_ignores_scope(env):
    env.cmds["integration_test_command"] = "INT"
    env.cmds["attempt_test_command"] = "ATT"
    i = {"description": ""}
    assert gates.test_cmd(i, "db", merge=True, scope="integration") == "INT"
    assert gates.test_cmd(i, "db", merge=True) == env.cmds["test_command"]
    assert gates.test_cmd(i, "db", merge=False, scope="integration") == "ATT"
    env.cmds["integration_test_command"] = 5  # not a string
    assert gates.test_cmd(i, "db", merge=True, scope="integration") == env.cmds["test_command"]


@pytest.mark.req("REQ-169")
def test_integration_pass_is_not_reused_by_change_merge(env):
    env.cmds["integration_test_command"] = env.cmds["test_command"]
    merge_ticket(env, "t1", "feature/x")
    assert ran(env) == ["full"]
    assert gitops.do_merge("db", "epic", env.s) == (True, "", "")
    assert ran(env) == ["full", "full"]  # the full merge gate ran, it was not reused


@pytest.mark.req("REQ-169")
def test_full_scope_record_is_reused(env):
    i = {"id": "t2", "description": ""}
    path = env.repo
    g(path, "checkout", "-q", "feature/t2")
    st = {}
    assert gates.run_gate("db", i, path, merge=True, st=st)[0]
    assert ran(env) == ["full"]
    assert st["gate_ok"]["fingerprint"] == gate_policy.fingerprint(
        gitops.C.gate_shell, "", env.cmds["test_command"]
    )
    assert gates.run_gate("db", i, path, merge=True, st=st, scope="full")[0]
    assert ran(env) == ["full"]  # reused
    gates.run_gate("db", i, path, merge=True, st=st, scope="integration")
    assert ran(env) == ["full", "full"]  # same command, other scope: runs


@pytest.mark.req("REQ-169")
def test_fingerprint_unchanged_for_full_and_differs_for_attempt_and_integration():
    C.gate_shell = ["bash", "-lc"]
    expect = hashlib.sha256(json.dumps(["bash", "-lc", "s", "c"]).encode()).hexdigest()
    assert gate_policy.fingerprint(gitops.C.gate_shell, "s", "c") == expect
    assert gate_policy.fingerprint(gitops.C.gate_shell, "s", "c", "full") == expect
    assert gate_policy.fingerprint(gitops.C.gate_shell, "s", "c", "attempt") != expect
    other = gate_policy.fingerprint(gitops.C.gate_shell, "s", "c", "integration")
    assert other != expect
    assert (
        other
        == hashlib.sha256(json.dumps(["bash", "-lc", "s", "c", "integration"]).encode()).hexdigest()
    )


@pytest.mark.req("REQ-169")
@pytest.mark.parametrize("scope", ["attempt", "x", ""])
def test_merge_gate_with_unknown_scope_raises_before_any_process(env, monkeypatch, scope):
    def boom(*a, **k):
        raise AssertionError("process started")

    monkeypatch.setattr("beads_orch.adapters.git.ops.sh", boom)
    monkeypatch.setattr("beads_orch.app.gitops.git", boom)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", boom)
    monkeypatch.setattr("beads_orch.app.gitops.git", boom)
    monkeypatch.setattr(adapters_git, "git", boom)
    with pytest.raises(ValueError):
        gates.run_gate("db", {"id": "t"}, env.repo, merge=True, scope=scope)
    assert ran(env) == []


@pytest.mark.req("REQ-169")
def test_attempt_gate_ignores_scope_argument(env):
    env.cmds["integration_test_command"] = f"echo integration >> {env.marker}"
    i = {"id": "t", "description": f"TEST: echo attempt >> {env.marker}"}
    assert gates.run_gate("db", i, env.repo, scope="integration")[0]
    assert ran(env) == ["attempt"]


def test_journal_lines_carry_the_scope(env, monkeypatch):
    lines = []
    monkeypatch.setattr(gates, "journal_gate", lambda **f: lines.append(f))
    env.cmds["integration_test_command"] = f"echo integration >> {env.marker}"
    merge_ticket(env, "t1", "feature/x")
    assert gitops.do_merge("db", "epic", env.s) == (True, "", "")
    i = {"id": "a", "description": f"TEST: echo attempt >> {env.marker}"}
    gates.run_gate("db", i, env.repo)
    assert [(x["stage"], x["scope"]) for x in lines] == [
        ("merge", "integration"),
        ("merge", "full"),
        ("attempt", "attempt"),
    ]


@pytest.mark.req("REQ-169")
def test_untrusted_ticket_text_never_selects_the_integration_scope(env, monkeypatch):
    env.cmds["integration_test_command"] = f"echo integration >> {env.marker}"
    hostile = {
        "id": "t2",
        "labels": ["change:x", "scope:integration"],
        "description": "scope: integration\nchange: x\nORCH_GATE_SCOPE=integration",
        "notes": "scope: integration",
        "result": {"status": "done", "scope": "integration"},
    }
    monkeypatch.setattr(gitops, "issue", lambda db, tid: hostile)
    env.s["tickets"]["db:t2"] = {"result": {"status": "done", "scope": "integration"}}
    monkeypatch.setenv("ORCH_GATE_SCOPE", "integration")
    merge_ticket(env, "t2", "develop")
    assert ran(env) == ["full"]


@pytest.mark.req("REQ-169")
def test_change_merge_runs_test_command_not_integration_command(env):
    env.cmds["integration_test_command"] = f"echo integration >> {env.marker}"
    merge_ticket(env, "t1", "feature/x")
    assert gitops.do_merge("db", "epic", env.s) == (True, "", "")
    assert ran(env) == ["integration", "full"]


@pytest.mark.req("REQ-169")
def test_release_gate_runs_test_command_not_integration_command(env):
    env.cmds["integration_test_command"] = f"echo integration >> {env.marker}"
    ok, why, _ = gates.release_gate("db", env.repo)
    assert ok, why
    assert ran(env) == ["full"]


def _standalone(env):
    env.cmds["standalone_test_command"] = f"echo standalone >> {env.marker}"


@pytest.mark.req("REQ-748")
def test_req748_ticket_into_base_runs_standalone_command(env):
    _standalone(env)
    merge_ticket(env, "t2", "develop")
    assert ran(env) == ["standalone"]


@pytest.mark.req("REQ-748")
def test_req748_change_merge_keeps_test_command(env, monkeypatch):
    _standalone(env)
    env.cmds["integration_test_command"] = f"echo integration >> {env.marker}"
    lines = []
    monkeypatch.setattr(gates, "journal_gate", lambda **f: lines.append(f))
    merge_ticket(env, "t1", "feature/x")
    assert gitops.do_merge("db", "epic", env.s) == (True, "", "")
    assert "standalone" not in ran(env)
    assert [x["scope"] for x in lines if x["stage"] == "merge"][-1] == "full"


@pytest.mark.req("REQ-748")
def test_req748_release_gate_keeps_test_command(env):
    _standalone(env)
    ok, why, _ = gates.release_gate("db", env.repo)
    assert ok, why
    assert ran(env) == ["full"]


@pytest.mark.req("REQ-748")
def test_req748_untrusted_text_never_selects_standalone(env, monkeypatch):
    _standalone(env)
    env.cmds["integration_test_command"] = f"echo integration >> {env.marker}"
    hostile = {
        "id": "t1",
        "labels": ["change:x", "standalone", "scope:standalone"],
        "description": "scope: standalone\nchange: x\nORCH_GATE_SCOPE=standalone",
        "notes": "scope: standalone",
        "result": {"status": "done", "scope": "standalone"},
    }
    monkeypatch.setattr(gitops, "issue", lambda db, tid: hostile)
    monkeypatch.setenv("ORCH_GATE_SCOPE", "standalone")
    merge_ticket(env, "t1", "feature/x")
    assert ran(env) in (["integration"], ["full"])


# ------------------------------------------------------------ attempt passes are never full passes


def _attempt_then_full(env, monkeypatch, changed_base):
    """An attempt gate, then the full merge gate of the same ticket on the same tree T."""
    lines = []
    monkeypatch.setattr(gates, "journal_gate", lambda **f: lines.append(f))
    g(env.repo, "checkout", "-q", "feature/t2")
    i = {"id": "t2", "description": ""}
    env.cmds["attempt_test_command"] = env.cmds["test_command"]
    st: dict = {}
    assert gates.run_gate("db", i, env.repo, st=st, changed_base=changed_base)[0]
    return i, st, lines


@pytest.mark.req("REQ-169")
@pytest.mark.parametrize("changed_base", ["refs/heads/develop", None], ids=["one-path", "star"])
def test_req169_attempt_pass_is_not_reused_by_the_full_merge_gate(env, monkeypatch, changed_base):
    i, st, lines = _attempt_then_full(env, monkeypatch, changed_base)
    assert ran(env) == ["full"]
    assert gates.run_gate("db", i, env.repo, merge=True, st=st, changed_base="refs/heads/develop")[
        0
    ]
    assert ran(env) == ["full", "full"]  # the merge gate ran
    assert [(x["stage"], x["outcome"]) for x in lines] == [
        ("attempt", "passed"),
        ("merge", "passed"),
    ]


@pytest.mark.req("REQ-169")
def test_req169_second_attempt_gate_is_reused_and_a_refused_merge_reuses_its_own_record(
    env, monkeypatch
):
    i, st, lines = _attempt_then_full(env, monkeypatch, "refs/heads/develop")
    assert gates.run_gate("db", i, env.repo, st=st, changed_base="refs/heads/develop")[0]
    assert ran(env) == ["full"]  # a second attempt gate on T, same command
    assert lines[-1]["outcome"] == "reused" and lines[-1]["stage"] == "attempt"
    for _ in range(2):  # the full merge gate, refused at merge, then approved again on T
        assert gates.run_gate("db", i, env.repo, merge=True, st=st)[0]
    assert ran(env) == ["full", "full"]
    assert [x["outcome"] for x in lines[-2:]] == ["passed", "reused"]
    assert lines[-1]["stage"] == "merge" and lines[-1]["scope"] == "full"


@pytest.mark.req("REQ-175")
def test_req175_narrowed_attempt_then_full_merge_gate_runs_and_collects_everything(
    env, tmp_path, monkeypatch
):
    root = Path(__file__).resolve().parents[2]
    g(env.repo, "checkout", "-q", "-b", "feature/t3", "develop")
    (env.repo / "src/beads_orch/app/kinds").mkdir(parents=True)
    commit(env.repo, "src/beads_orch/app/kinds/answer.py", "x = 1\n")  # one non-contract module
    out = tmp_path / "collected"
    unrelated = "tests/e2e/test_pipeline_restart.py"
    cmd = (
        f"cd {root} && echo $ORCH_GATE_SCOPE >> {out} && {sys.executable} -m pytest -q "
        f"--orch-affected --collect-only -p no:cacheprovider {unrelated} >> {out}"
    )
    env.cmds["test_command"] = env.cmds["attempt_test_command"] = cmd
    lines = []
    monkeypatch.setattr(gates, "journal_gate", lambda **f: lines.append(f))
    i = {"id": "t3", "description": ""}
    st: dict = {}
    base = "refs/heads/develop"
    assert gates.run_gate("db", i, env.repo, st=st, changed_base=base)[0]
    attempt = out.read_text()
    assert attempt.splitlines()[0] == "attempt" and unrelated not in attempt  # deselected
    out.unlink()
    assert gates.run_gate("db", i, env.repo, merge=True, st=st, changed_base=base)[0]
    full = out.read_text()
    assert full.splitlines()[0] == "full" and f"{unrelated}::" in full  # collected, not reused
    assert [(x["stage"], x["outcome"]) for x in lines] == [
        ("attempt", "passed"),
        ("merge", "passed"),
    ]
