"""Gate rule choice with hostile paths and git edges (ADR-0061, REQ-31 (f), REQ-322, REQ-323)."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.adapters.git import ops as git_ops
from beads_orch.app import gate as gates
from beads_orch.app import gitops
from beads_orch.app.agents import Part
from beads_orch.app.gitops import C
from beads_orch.app.kinds import work
from beads_orch.platform import util
from tests.kinds_modules import patch_kinds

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
        "tickets": {"t1": {}},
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
    if not checkout:
        g(e.repo, "checkout", "-q", "develop")


def ran(e):
    return e.marker.read_text().split() if e.marker.exists() else []


def attempt(e, base="refs/heads/develop"):
    return gates.run_gate("db", {"id": "t", "description": ""}, e.repo, st={}, changed_base=base)


def spy_sh(e):
    """Record every `sh` call of the gate; return the list of (argv, extra_env)."""
    calls: list = []
    real = git_ops.sh

    def spy(cmd, *a, **k):
        calls.append((list(cmd), dict(k.get("extra_env") or {})))
        return real(cmd, *a, **k)

    for mod in (git_ops, gate_adapter, util):  # the diff, the tree reading and the gate shell
        e.mp.setattr(mod, "sh", spy)
    return calls


HOSTILE = [
    "a\nb.md",
    "\x1b[31m.md",
    "a b.md",
    "a b.md",
    "-rf",
    "$(touch pwned).md",
    "x" * 250,
]


@pytest.mark.req("REQ-31")
@pytest.mark.parametrize("name", HOSTILE)
def test_req31_f_hostile_paths_never_reach_the_gate(env, name):
    env.cmds["gate_rules"] = [rule("docs", ["docs/**"], f"echo docs >> {env.marker}")]
    calls = spy_sh(env)
    ticket(env, "t2", ["docs/" + name], checkout=True)
    assert attempt(env)[0]
    assert ran(env) == ["docs"]
    gate_calls = [c for c in calls if c[0][: len(C.gate_shell)] == C.gate_shell]
    assert len(gate_calls) == 1
    argv, genv = gate_calls[0]
    assert name not in " ".join(argv) and name not in "".join(genv.values())
    assert name not in "".join(genv)
    assert not list(env.tmp.rglob("pwned"))
    chosen = [x for x in env.lines if "gate rules" in x]
    assert chosen == ["t: gate rules docs chosen for 1 changed paths"]
    # the same name outside docs/: the reason is one printable line, at most 200 characters
    env.lines.clear()
    ticket(env, "t3", [name], checkout=True)
    assert attempt(env)[0]
    assert ran(env) == ["docs", "full"]
    (line,) = [x for x in env.lines if "gate rules not used" in x]
    prefix = "t: gate rules not used: "
    reason = line[len(prefix) :]
    assert len(line.splitlines()) == 1 and line.isprintable()
    assert reason.endswith(" matches no rule")
    shown = reason[: -len(" matches no rule")]
    assert len(shown) <= 200
    if len(name) > 200:
        assert len(shown) == 200


def test_changed_paths_parsing(env):
    ticket(env, "t2", ["a\nb", "c.md", "docs/-x"], checkout=True)
    repo = str(env.repo)
    assert gate_adapter.changed_paths(repo, "refs/heads/develop") == ("a\nb", "c.md", "docs/-x")
    assert gate_adapter.changed_paths(repo, "refs/heads/missing") is None
    assert gate_adapter.changed_paths(repo, None) is None
    assert gate_adapter.changed_paths(str(env.tmp), "refs/heads/develop") is None  # not a repo
    g(env.repo, "checkout", "-q", "develop")
    assert gate_adapter.changed_paths(repo, "refs/heads/develop") == ()
    # an empty record and a trailing NUL are dropped
    env.mp.setattr(
        gate_adapter, "sh", lambda *a, **k: SimpleNamespace(returncode=0, stdout="a\0\0b\0")
    )
    assert gate_adapter.changed_paths(repo, "refs/heads/develop") == ("a", "b")
    env.mp.setattr(
        gate_adapter, "sh", lambda *a, **k: SimpleNamespace(returncode=128, stdout="a\0")
    )
    assert gate_adapter.changed_paths(repo, "refs/heads/develop") is None


def test_missing_ref_log_reason_differs_from_no_paths(env):
    env.cmds["gate_rules"] = [rule("docs", ["docs/**"], "true")]
    ticket(env, "t2", ["docs/a.md"], checkout=True)
    assert attempt(env, "refs/heads/missing")[0]
    assert "t: gate rules not used: changed paths unknown" in env.lines
    env.lines.clear()
    assert attempt(env, "refs/heads/feature/t2")[0]
    assert "t: gate rules not used: no changed paths" in env.lines


@pytest.mark.req("REQ-31")
def test_req31_f_attempt_diff_uses_full_ref(env):
    """process_work commits the agent's change, then diffs against refs/heads/<merge_base>."""
    env.cmds["gate_rules"] = [rule("docs", ["docs/**"], f"echo docs >> {env.marker}")]
    ticket(env, "t2", ["docs/a.md"], checkout=True)
    g(env.repo, "tag", "develop", "HEAD")  # a short `develop` would name this tag, an empty diff
    mp, repo = env.mp, env.repo
    mp.setattr(C, "tools", {}, raising=False)
    seen: dict = {}

    def agent(*a, **k):
        (repo / "docs").mkdir(exist_ok=True)
        (repo / "docs" / "new.md").write_text("new\n")  # left uncommitted on purpose
        assert g(repo, "status", "--porcelain")
        return True, {"status": "done", "summary": "s"}, {"kind": "ok", "tool": "t"}

    real = git_ops.sh

    def spy(cmd, *a, **k):
        if list(cmd[:2]) == ["git", "diff"]:
            seen.setdefault("diffs", []).append(list(cmd))
            seen["head_has_file"] = g(repo, "ls-tree", "-r", "--name-only", "HEAD")
            seen["status"] = g(repo, "status", "--porcelain")
        return real(cmd, *a, **k)

    mp.setattr(gate_adapter, "sh", spy)
    from contextlib import nullcontext

    stubs = {
        "_select_tool": lambda *a, **k: "t",
        "ticket_worktree": lambda *a, **k: (repo, "feature/t2"),
        "set_status": lambda *a, **k: None,
        "claimed": lambda *a, **k: True,
        "ticket_base": lambda *a, **k: "develop",
        "resolution_of": lambda *a, **k: None,
        "base_of": lambda db: "develop",
        "sync_with_base": lambda *a, **k: True,
        "reference_lease": lambda *a, **k: nullcontext((None, [])),
        "render": lambda *a, **k: "p",
        "render_parts": lambda *a, **k: [Part("", "role-prompt", "p")],
        "ticket_context_parts": lambda *a, **k: [Part("", "ticket", "")],
        "ticket_context": lambda *a, **k: "",
        "_earlier_attempt": lambda *a, **k: "",
        "run_agent": agent,
        "note_run": lambda rec, meta: rec,
        "route_questions": lambda *a, **k: False,
        "handle_unavailable": lambda *a, **k: False,
        "_questions": lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
        "ensure_base": lambda *a, **k: ("ok", []),
        "_plan_mitigations": lambda *a, **k: None,
        "merge_or_hold": lambda *a, **k: seen.update(merged=True),
        "emit": lambda *a, **k: None,
        "log": lambda *a, **k: None,
    }
    for n, v in stubs.items():
        patch_kinds(mp, n, v)
    mp.setattr(gates, "note_gate_commit", lambda *a, **k: None)
    i = {"id": "t2", "title": "T", "description": "", "labels": []}
    work.process_work("db", i, "impl", {"run_tests": True, "review_role": ""}, env.s)
    assert seen.get("merged")
    assert any("refs/heads/develop...HEAD" in a for d in seen["diffs"] for a in d)
    assert not any(
        "develop...HEAD" in a and "refs/heads/" not in a for d in seen["diffs"] for a in d
    )
    assert "docs/new.md" in seen["head_has_file"].splitlines()  # committed before the diff
    assert seen["status"] == ""
    assert ran(env) == ["docs"]
    assert "t2: gate rules docs chosen for 2 changed paths" in env.lines


@pytest.mark.req("REQ-31")
def test_req31_f_choice_ignores_changed_file(env):
    rewrite = f"printf 'src/x.py\\0' > \"$ORCH_GATE_CHANGED\" && echo docs >> {env.marker}"
    env.cmds["gate_rules"] = [rule("docs", ["docs/**"], rewrite)]
    ticket(env, "t2", ["docs/a.md"], checkout=True)
    i = {"id": "t2", "description": ""}
    for _ in range(2):
        assert gates.run_gate("db", i, env.repo, merge=True, changed_base="refs/heads/develop")[0]
    assert ran(env) == ["docs", "docs"]
    chosen = [x for x in env.lines if "gate rules" in x]
    assert chosen == ["t2: gate rules docs chosen for 1 changed paths"] * 2
