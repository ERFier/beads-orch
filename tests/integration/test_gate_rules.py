"""Gate rules at run_gate (ADR-0061 Decisions 3 to 5): which command a gate runs, on temporary repos.

Gate commands are real shell commands that append to a marker file, so a test sees which command
ran, whether it ran at all and whether a record was reused.
"""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.adapters import git as adapters_git
from beads_orch.app import gate as gates
from beads_orch.app import gitops
from beads_orch.app.gitops import C
from beads_orch.platform import journal
from beads_orch.services import gate as gate_policy
from beads_orch.store.tickets import tickets as ticket_repo

pytestmark = pytest.mark.component("gate")


def g(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def rule(name, paths, command, stages=None):
    r = {"name": name, "paths": paths, "command": command}
    if stages is not None:
        r["stages"] = stages
    return r


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "develop")
    g(repo, "config", "user.name", "T")
    g(repo, "config", "user.email", "t@example.com")
    g(repo, "config", "commit.gpgsign", "false")
    (repo / "README.md").write_text("one\n")
    g(repo, "add", "README.md")
    g(repo, "commit", "-qm", "init")
    g(repo, "branch", "feature/x")  # the integration branch
    marker = tmp_path / "marker"
    cmds = {"test_command": f"echo full >> {marker}", "gate_rules": []}
    monkeypatch.setattr(C, "repos", {"db": cmds}, raising=False)
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {"journal": False}, raising=False)
    monkeypatch.setattr(C, "wt_root", tmp_path / "wt", raising=False)
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "data" / "state.json", raising=False)
    monkeypatch.setenv("MARK", str(marker))
    lines: list[str] = []
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda msg, *a, **k: lines.append(str(msg)))
    monkeypatch.setattr(
        "beads_orch.adapters.git.ops.log", lambda msg, *a, **k: lines.append(str(msg))
    )
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda msg, *a, **k: lines.append(str(msg)))
    monkeypatch.setattr(gates, "log", lambda msg, *a, **k: lines.append(str(msg)))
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
    for name in ("emit", "notify_event", "bd_close", "label_add", "label_rm"):
        monkeypatch.setattr(gitops, name, lambda *a, **k: None)
    rec = {
        "epic": "epic",
        "integration": True,
        "integration_branch": "feature/x",
        "tickets": {"t1": []},
        "change_merge": "pending",
    }
    s = {"specs": {"db:x": rec}, "index": {}, "tickets": {}, "reviews": {}, "wps": {}}
    return SimpleNamespace(
        repo=repo, marker=marker, cmds=cmds, s=s, lines=lines, tmp=tmp_path, mp=monkeypatch
    )


def ticket(e, tid, files, parent="develop", checkout=False):
    """A branch feature/<tid> off `parent` that adds `files`; `checkout` leaves it checked out."""
    g(e.repo, "checkout", "-q", "-b", f"feature/{tid}", parent)
    for name in files:
        (e.repo / name).parent.mkdir(parents=True, exist_ok=True)
        (e.repo / name).write_text("x\n")
        g(e.repo, "add", "--", name)
    g(e.repo, "commit", "-qm", tid)
    ticket_repo(e.s).put(ticket_repo(e.s).ticket("db", tid).evolve(branch=f"feature/{tid}"))
    if not checkout:
        g(e.repo, "checkout", "-q", "develop")


def ran(e):
    return e.marker.read_text().split() if e.marker.exists() else []


def merge(e, tid, target):
    return gitops.do_merge("db", tid, e.s, target)


def attempt(e, st, i=None, base="refs/heads/develop"):
    i = i or {"id": "t", "description": ""}
    return gates.run_gate("db", i, e.repo, st=st, changed_base=base)


@pytest.mark.req("REQ-322")
def test_req322_base_merge_docs_only(env):
    env.cmds["gate_rules"] = [rule("docs", ["openspec/**"], f"echo docs >> {env.marker}", ["base"])]
    ticket(env, "t2", ["openspec/changes/x/proposal.md"])
    assert merge(env, "t2", "develop")[0]
    assert ran(env) == ["docs"]
    assert "t2: gate rules docs chosen for 1 changed paths" in env.lines


@pytest.mark.req("REQ-322")
def test_req322_two_rules(env):
    env.cmds["gate_rules"] = [
        rule("docs", ["docs/**"], f"echo docs >> {env.marker}"),
        rule("code", ["src/**"], f"echo code >> {env.marker}"),
    ]
    ticket(env, "t2", ["docs/a.md", "src/b.py"])
    assert merge(env, "t2", "develop")[0]
    assert ran(env) == ["docs", "code"]
    assert "t2: gate rules docs, code chosen for 2 changed paths" in env.lines
    # a failing first command fails the gate and the second never runs
    env.marker.unlink()
    env.cmds["gate_rules"][0]["command"] = "false"
    ticket(env, "t3", ["docs/c.md", "src/d.py"])
    ok, _why, kind = merge(env, "t3", "develop")
    assert not ok and kind == "gate"
    assert ran(env) == []


@pytest.mark.req("REQ-322")
def test_req322_integration_and_stage(env):
    env.cmds["gate_rules"] = [
        rule("docs", ["docs/**"], f"echo docs >> {env.marker}", ["integration"])
    ]
    ticket(env, "t2", ["docs/a.md"])
    assert merge(env, "t2", "develop")[0]
    assert ran(env) == ["full"]  # stage not listed
    ticket(env, "t1", ["docs/b.md"], parent="feature/x")
    assert merge(env, "t1", "feature/x")[0]
    assert ran(env) == ["full", "docs"]


@pytest.mark.req("REQ-322")
def test_req322_attempt(env):
    env.cmds["attempt_test_command"] = f"echo unit >> {env.marker}"
    env.cmds["gate_rules"] = [rule("docs", ["docs/**"], f"echo docs >> {env.marker}")]
    ticket(env, "t2", ["docs/a.md"], checkout=True)
    assert attempt(env, {})[0]
    assert ran(env) == ["docs"]
    # the ticket's gate command wins
    i = {"id": "t", "metadata": {"test": f"echo line >> {env.marker}"}}
    assert attempt(env, {}, i)[0]
    assert ran(env) == ["docs", "line"]
    # the check prefix stays and the recorded command holds the rule's command
    env.cmds["attempt_check_command"] = "true"
    env.cmds["gate_rules"][0]["command"] = "echo make-docs"
    st: dict = {}
    assert attempt(env, st)[0]
    assert st["last_gate"]["command"] == "true && echo make-docs"


@pytest.mark.req("REQ-322")
def test_req322_hostile_path(env):
    env.cmds["gate_rules"] = [rule("docs", ["docs/**"], f"echo docs >> {env.marker}")]
    ticket(env, "t2", ["docs/$(touch pwned).md"], checkout=True)
    st: dict = {}
    assert attempt(env, st)[0]
    assert ran(env) == ["docs"]
    assert "pwned" not in st["last_gate"]["command"]
    assert not any("pwned" in line and "gate rules" not in line for line in env.lines)
    assert [x for x in env.lines if "gate rules" in x] == [
        "t: gate rules docs chosen for 1 changed paths"
    ]
    assert not list(env.tmp.rglob("pwned"))


@pytest.mark.req("REQ-322")
def test_req322_reuse_by_command(env):
    env.cmds["gate_rules"] = [rule("docs", ["docs/**"], f"echo docs >> {env.marker}")]
    ticket(env, "t2", ["docs/a.md"], checkout=True)
    st: dict = {}
    run = lambda: gates.run_gate(  # noqa: E731
        "db",
        {"id": "t2", "description": ""},
        env.repo,
        merge=True,
        st=st,
        changed_base="refs/heads/develop",
    )
    assert run()[0]
    assert run()[0]
    assert ran(env) == ["docs"]  # same tree, same chosen command: reused
    env.cmds["gate_rules"][0]["paths"] = ["other/**"]
    assert run()[0]
    assert ran(env) == ["docs", "full"]  # no matching rule, another command: runs


@pytest.mark.req("REQ-323")
def test_req323_uncovered_path(env):
    env.cmds["gate_rules"] = [rule("docs", ["docs/**"], f"echo docs >> {env.marker}")]
    ticket(env, "t2", ["docs/a.md", "src/b.py"])
    assert merge(env, "t2", "develop")[0]
    assert ran(env) == ["full"]
    assert "t2: gate rules not used: src/b.py matches no rule" in env.lines


@pytest.mark.req("REQ-323")
def test_req323_diff_fails(env):
    env.cmds["gate_rules"] = [rule("docs", ["docs/**"], f"echo docs >> {env.marker}")]
    env.cmds["test_command"] = f"tr '\\0' '\\n' < \"$ORCH_GATE_CHANGED\" >> {env.marker}"
    ticket(env, "t2", ["docs/a.md"], checkout=True)
    i = {"id": "t2", "description": ""}
    ok = gates.run_gate("db", i, env.repo, merge=True, changed_base="refs/heads/gone")[0]
    assert ok
    assert ran(env) == ["*"]
    assert "t2: gate rules not used: changed paths unknown" in env.lines


@pytest.mark.req("REQ-323")
def test_req323_no_rerun(env):
    env.cmds["gate_rules"] = [rule("docs", ["docs/**"], "false")]
    env.cmds["gate_rerun"] = f"echo rerun >> {env.marker}"
    ticket(env, "t2", ["docs/a.md"])
    ok, _why, kind = merge(env, "t2", "develop")
    assert not ok and kind == "gate"
    assert ran(env) == []
    # a gate without rules still reruns (the rerun is what the rule gate skipped)
    env.cmds["gate_rules"] = []
    env.cmds["test_command"] = "false"
    assert merge(env, "t2", "develop")[0]  # passes on its rerun
    assert ran(env) == ["rerun"]


@pytest.mark.req("REQ-323")
def test_req323_release_full(env):
    env.cmds["gate_rules"] = [rule("all", ["**"], f"echo docs >> {env.marker}", ["base"])]
    ticket(env, "t2", ["docs/a.md"], checkout=True)
    assert gates.release_gate("db", env.repo)[0]
    assert ran(env) == ["full"]


@pytest.mark.req("REQ-323")
def test_req323_no_rules(env):
    env.cmds["attempt_test_command"] = f"echo unit >> {env.marker}"
    env.cmds["attempt_check_command"] = "true"
    del env.cmds["gate_rules"]
    scripts = []
    real = gate_adapter.stage_run

    def spy(db, path, setup, command, *a, **k):
        scripts.append((command, k.get("check", "")))
        return real(db, path, setup, command, *a, **k)

    real_diff = gate_adapter.changed_paths

    def no_diff(*a, **k):
        if not k.get("direct"):  # the attempt gate's direct diff is allowed (ADR-0175 D5)
            raise AssertionError("git diff ran without rules")
        return real_diff(*a, **k)

    env.mp.setattr(gate_adapter, "stage_run", spy)
    env.mp.setattr(gate_adapter, "changed_paths", no_diff)
    ticket(env, "t2", ["docs/a.md"], checkout=True)
    i = {"id": "t2", "description": ""}
    st: dict = {}
    assert attempt(env, st, i)[0]
    selected = gates.selected_cmd(i, "db", merge=False, scope="attempt")
    assert scripts[-1] == (selected, "true")
    assert st["last_gate"]["command"] == f"true && {selected}"
    assert st["gate_ok"]["fingerprint"] == gate_policy.fingerprint(
        gitops.C.gate_shell, "", f"true && {selected}", "attempt"
    )
    env.mp.setattr(gate_adapter, "changed_paths", real_diff)  # merge gates always diff
    for scope in ("full", "integration"):
        st = {}
        gates.run_gate("db", i, env.repo, merge=True, st=st, scope=scope)
        selected = gates.selected_cmd(i, "db", merge=True, scope=scope)
        assert scripts[-1] == (selected, "")
        assert st["gate_ok"]["fingerprint"] == gate_policy.fingerprint(
            gitops.C.gate_shell, "", selected, scope
        )
    assert not any("gate rules" in line for line in env.lines)


@pytest.mark.req("REQ-325")
def test_req325_journaled(env, tmp_path):
    env.mp.setattr(C, "data", tmp_path / "data", raising=False)
    (tmp_path / "data").mkdir()
    env.mp.setattr(C, "general", {"journal": True}, raising=False)
    env.cmds["gate_rules"] = [rule("docs", ["openspec/**"], f"echo docs >> {env.marker}", ["base"])]
    ticket(env, "t2", ["openspec/changes/x/proposal.md"])
    ticket(env, "t3", ["src/a.py"])
    assert merge(env, "t2", "develop")[0]
    assert merge(env, "t3", "develop")[0]
    lines = {x["ticket"]: x for x in journal.read() if x["type"] == "gate"}
    assert (lines["t2"]["stage"], lines["t2"]["scope"], lines["t2"]["rules"]) == (
        "merge",
        "full",
        ["docs"],
    )
    assert lines["t3"]["stage"] == "merge" and "rules" not in lines["t3"]
