"""A passed release gate resets the base gate count by the commit it tested (REQ-749)."""

from __future__ import annotations

import subprocess
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from beads_orch.adapters import git as adapters_git
from beads_orch.app import basegate
from beads_orch.app import gate as gates
from beads_orch.app.pipeline import release
from beads_orch.platform.config import C
from beads_orch.store.runs import PipelineRunRecord
from beads_orch.store.state import load_state


def g(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo, name):
    (repo / name).write_text(name)
    g(repo, "add", name)
    g(repo, "commit", "-qm", name)
    return g(repo, "rev-parse", "HEAD")


class Stop(Exception):
    pass


@pytest.fixture
def rel(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "develop")
    g(repo, "config", "user.name", "T")
    g(repo, "config", "user.email", "t@example.com")
    g(repo, "config", "commit.gpgsign", "false")
    e = SimpleNamespace(repo=repo, logs=[], gate=[(True, "", "")], wt=None)
    e.base = commit(repo, "base")
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "data" / "state.json", raising=False)
    monkeypatch.setattr(C, "general", {"journal": False}, raising=False)
    monkeypatch.setattr(
        C,
        "repos",
        {"db": {"standalone_test_command": "true", "test_command": "true"}},
        raising=False,
    )
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr(adapters_git, "repo_path", lambda db: repo)
    monkeypatch.setattr(basegate, "base_of", lambda db: "develop")
    monkeypatch.setattr(release, "log", e.logs.append)
    monkeypatch.setattr(release, "notify_event", lambda *a, **k: None)
    monkeypatch.setattr(gates, "test_cmd", lambda *a, **k: "true")

    @contextmanager
    def worktree(*a, **k):
        yield e.wt or repo

    def stop(*a, **k):
        raise Stop

    monkeypatch.setattr(release, "release_worktree", worktree)
    monkeypatch.setattr(gates, "release_gate", lambda *a, **k: e.gate[0])
    monkeypatch.setattr(release, "run_command", stop)  # the step ends after the gate
    e.monkeypatch = monkeypatch
    return e


def counted(*pairs):
    basegate._atomic(lambda d: [basegate.count(d, "db", t, c) for t, c in pairs] and None)


def start(e):
    ctx = SimpleNamespace(
        record=PipelineRunRecord(db="db", commit=e.base, change="x"),
        db="db",
        arg="",
        step="x",
        cfg={},
    )
    with pytest.raises(Stop):
        release._release_commit(ctx, {"version": "1.0.0", "branch": "release/1.0.0"}, ".", "f")


def since():
    e = load_state()["base_gate"]["db"]
    return e["since"], e["count"]


@pytest.mark.req("REQ-749")
def test_req749_a_merge_after_the_recorded_release_commit_stays_counted(rel):
    # the gate tests the release worktree HEAD: earlier merges are covered, the later one is not
    m1 = commit(rel.repo, "m1")
    g(rel.repo, "branch", "rc", "HEAD")
    m2 = commit(rel.repo, "m2")
    counted(("t1", m1), ("t2", m1), ("t3", m2))
    g(rel.repo, "checkout", "-q", "--detach", "rc")
    rel.wt = rel.repo  # the worktree is at the release commit
    start(rel)
    assert since() == (["t3"], 1)


@pytest.mark.req("REQ-749")
def test_req749_a_reused_release_worktree_resets_by_its_head(rel, tmp_path):
    m1 = commit(rel.repo, "m1")
    counted(("t1", m1))
    m2 = commit(rel.repo, "m2")
    counted(("t2", m2))
    wt = tmp_path / "wt"
    g(rel.repo, "worktree", "add", "-q", "--detach", str(wt), m1)
    rel.wt = wt  # reused, sitting at m1 though rec.commit is the older base
    start(rel)
    assert since() == (["t2"], 1)


@pytest.mark.req("REQ-749")
def test_req749_a_failing_release_gate_resets_nothing(rel):
    counted(("t1", commit(rel.repo, "m1")))
    rel.gate[0] = (False, "failed", "out")
    ctx = SimpleNamespace(
        record=PipelineRunRecord(db="db", commit=rel.base, change="x"),
        db="db",
        arg="",
        step="x",
        cfg={},
    )
    out = release._release_commit(ctx, {"version": "1.0.0", "branch": "release/1.0.0"}, ".", "f")
    assert out is not None and since() == (["t1"], 1)


@pytest.mark.req("REQ-749")
def test_req749_a_reset_error_is_logged_and_the_release_goes_on(rel):
    counted(("t1", commit(rel.repo, "m1")))

    def boom(db, gated, **kw):
        raise RuntimeError("no state")

    rel.monkeypatch.setattr(basegate, "reset_covered_saved", boom)
    start(rel)  # reached run_command: the release went on
    assert any("base gate count not reset: RuntimeError" in x for x in rel.logs)


@pytest.fixture
def mrg(tmp_path, monkeypatch):
    """A temporary repo and the merge gate of a ticket, run at scope `full` like a change merge."""
    from beads_orch.app import gitops
    from beads_orch.app.merge import _TestedGate
    from beads_orch.core.units import UnitKind, UnitRef
    from beads_orch.ports.gate_runner import GateRequest

    repo = tmp_path / "repo"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "develop")
    g(repo, "config", "user.name", "T")
    g(repo, "config", "user.email", "t@example.com")
    g(repo, "config", "commit.gpgsign", "false")
    (tmp_path / "data").mkdir()
    marker = tmp_path / "marker"
    cmds = {
        "test_command": f"echo full >> {marker}",
        "standalone_test_command": "true",
        "gate_rules": [],
    }
    for name, value in (
        ("repos", {"db": cmds}),
        ("gate_shell", ["bash", "-lc"]),
        ("general", {"journal": False}),
        ("wt_root", tmp_path / "wt"),
        ("data", tmp_path / "data"),
        ("state_file", tmp_path / "data" / "state.json"),
    ):
        monkeypatch.setattr(C, name, value, raising=False)
    for mod in ("beads_orch.app.gitops", "beads_orch.adapters.git.ops"):
        monkeypatch.setattr(f"{mod}.log", lambda *a, **k: None)
        monkeypatch.setattr(f"{mod}.base_of", lambda db: "develop")
        monkeypatch.setattr(f"{mod}.repo_path", lambda db: repo)
    monkeypatch.setattr(adapters_git, "repo_path", lambda db: repo)
    monkeypatch.setattr(basegate, "base_of", lambda db: "develop")
    monkeypatch.setattr(gates, "log", lambda *a, **k: None)
    monkeypatch.setattr(
        gitops, "issue", lambda db, tid: {"id": tid, "labels": [], "description": ""}
    )
    base = commit(repo, "base")

    def merge_gate(tid, name):
        """Commit `name` on a branch off develop and gate it like a merge (the gate decides)."""
        g(repo, "checkout", "-q", "-B", f"feature/{tid}", "develop")
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        commit(repo, name)
        gate = _TestedGate(gates.TicketGate(load_state(), "db", tid, {"id": tid}, "develop"), "db")
        request = GateRequest(UnitRef(UnitKind.TICKET, "db", tid), "full", "", repo)
        out = gate.run(request)
        g(repo, "checkout", "-q", "develop")
        return out, gate

    return SimpleNamespace(cmds=cmds, marker=marker, base=base, merge_gate=merge_gate)


@pytest.mark.req("REQ-749")
def test_req749_a_rule_chosen_merge_gate_leaves_the_count_a_full_one_resets_it(mrg):
    from beads_orch.app.merge import _reset_base_gate

    counted(("s1", mrg.base), ("s2", mrg.base), ("s3", mrg.base))
    mrg.cmds["gate_rules"] = [
        {
            "name": "docs",
            "paths": ["docs/**"],
            "command": f"echo docs >> {mrg.marker}",
            "stages": ["base"],
        }
    ]
    out, gate = mrg.merge_gate("t1", "docs/a.md")
    assert out.passed and not out.full and gate.tested is None
    assert mrg.marker.read_text().split() == ["docs"]  # the rule's command ran, not test_command
    _reset_base_gate("db", "t1", gate.tested)
    assert since() == (["s1", "s2", "s3"], 3)
    out, gate = mrg.merge_gate("t2", "src/b.py")
    assert out.passed and out.full and gate.tested
    assert mrg.marker.read_text().split() == ["docs", "full"]
    _reset_base_gate("db", "t2", gate.tested)
    assert since() == ([], 0)
