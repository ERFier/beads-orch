"""REQ-684, REQ-685: the repo's fix_command runs before orch commits a done or defect result.

`kinds.process_work` on a temporary git repo with a stand-in agent that edits the worktree; the
fix commands are plain shell (`sed`, `touch`, `test`).
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.app import gate as gates
from beads_orch.app import gitops
from beads_orch.app import gitops as app_gitops
from beads_orch.app.agents import Part
from beads_orch.app.kinds import work as kinds_work
from beads_orch.platform.config import C
from tests.integration.test_req_change_integration_sync import world  # noqa: F401
from tests.integration.test_req_integration_conflicts import (  # noqa: F401
    bd,
    run,
    tickets,
)
from tests.integration.test_req_integration_conflicts import g as _g
from tests.kinds_modules import patch_kinds
from tests.unit.test_loop_merge_queues import world as loop_world  # noqa: F401

pytestmark = pytest.mark.component("dispatch")


def _git(path, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@e", *args],
        cwd=path,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def work(tmp_path, monkeypatch):
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "a.txt").write_text("a\n")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-qm", "init")
    for k, v in (("NAME", "t"), ("EMAIL", "t@e")):
        monkeypatch.setenv(f"GIT_AUTHOR_{k}", v)
        monkeypatch.setenv(f"GIT_COMMITTER_{k}", v)
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "tools", {}, raising=False)
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)

    w = SimpleNamespace(
        repo=repo, logs=[], failed=[], gates=[], act=None, result={"status": "done"}
    )
    w.st = {"attempts": 0, "history": []}
    w.s = {"tickets": {"db:t-1": w.st}}
    w.issue = {"id": "t-1", "metadata": {"test": "git diff --quiet HEAD"}}

    def run_agent(db, tool, prompt, cwd, tid, refs, **kw):
        if w.act:
            w.act(Path(cwd))
        return True, dict(w.result), {"kind": "ok", "tool": "t"}

    real_gate = gates.run_gate

    def run_gate(db, issue, path, **kw):
        out = real_gate(db, issue, path, **kw)
        w.gates.append((out[0], _git(path, "rev-parse", "HEAD")))
        return False, "stop here", "code"  # end the run right after the attempt gate

    stubs = {
        "run_agent": run_agent,
        "_select_tool": lambda *a, **k: "t",
        "set_status": lambda *a: None,
        "claimed": lambda *a: True,
        "ticket_worktree": lambda *a: (str(repo), "main"),
        "ticket_base": lambda *a: "main",
        "resolution_of": lambda *a: None,
        "sync_with_base": lambda *a, **k: True,
        "reference_lease": lambda *a, **k: nullcontext(("/snap", [])),
        "render": lambda *a, **k: "p",
        "render_parts": lambda *a, **k: [Part("", "role-prompt", "p")],
        "ticket_context_parts": lambda *a, **k: [Part("", "ticket", "")],
        "ticket_context": lambda *a: "",
        "route_questions": lambda *a: False,
        "handle_unavailable": lambda *a, **k: False,
        "_questions": lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
        "commit_subject": lambda *a, **k: "s",
        "commit_body": lambda *a, **k: "b",
        "ensure_base": lambda *a, **k: ("ok", []),
        "create_child": lambda *a, **k: ("t-2", False),
        "dep_add": lambda *a: None,
        "fail": lambda db, i, role, rc, s, why: w.failed.append(why),
        "log": lambda m: w.logs.append(m),
    }
    for name, fn in stubs.items():
        patch_kinds(monkeypatch, name, fn)
    monkeypatch.setattr(gates, "run_gate", run_gate)

    def go(role="w"):
        kinds_work.process_work("db", w.issue, role, {"kind": "work"}, w.s)

    w.go = go
    w.files = lambda ref="HEAD": _git(repo, "ls-tree", "-r", "--name-only", ref).split("\n")
    return w


def _write(name, text):
    return lambda cwd: (cwd / name).write_text(text)


def test_req684_formatter_changes_are_committed(work):
    C.repos["db"]["fix_command"] = "sed -i 's/  *$//' a.txt"
    work.act = _write("a.txt", "x   \n")
    work.go()
    assert _git(work.repo, "show", "HEAD:a.txt") == "x"
    assert work.gates == [(True, _git(work.repo, "rev-parse", "HEAD"))]


def test_req684_setup_applies(work):
    C.repos["db"].update(
        gate_setup="export FIX_MARK=1", fix_command='test "$FIX_MARK" = 1 && touch fixed'
    )
    work.act = _write("b.txt", "b\n")
    work.go()
    assert "fixed" in work.files()


def test_req684_defect_result(work):
    C.repos["db"]["fix_command"] = "touch fixed"
    work.act = _write("test_new.py", "t\n")
    work.result = {"status": "defect", "defects": ["bug"]}
    work.go("test")
    assert {"fixed", "test_new.py"} <= set(work.files())
    assert work.gates == []  # a defect result ends before the gate


def test_req684_resolution_ticket(run, monkeypatch):  # noqa: F811
    fixer = "! grep -q '<<<<<<<' a.py && git ls-files -u | wc -l | grep -qx 0 && touch fixed"
    monkeypatch.setattr(gitops.C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)  # read by gatebackends
    monkeypatch.setattr(gitops.C, "repos", {"db": {"fix_command": fixer}}, raising=False)
    run.go()
    wt = str(run.wt)
    assert "fixed" in _g(wt, "ls-tree", "-r", "--name-only", "HEAD").split("\n")
    assert _g(wt, "log", "-1", "--format=%s") == "Merge branch 'develop' into feature/x"
    assert len(_g(wt, "log", "-1", "--format=%P").split()) == 2


def test_req684_failed_result(work):
    C.repos["db"]["fix_command"] = "touch fixed"
    work.act = _write("b.txt", "b\n")
    work.result = {"status": "failed", "summary": "nope"}
    work.go()
    assert not (work.repo / "fixed").exists()
    assert work.failed == ["nope"]


def test_req685_fixer_exits_non_zero(work):
    C.repos["db"]["fix_command"] = "touch partial && exit 3"
    work.act = _write("b.txt", "b\n")
    work.go()
    assert "partial" in work.files()
    assert "t-1: fix command failed (exit 3)" in work.logs
    assert "Fix command failed (exit 3)" in work.st["history"]
    assert [ok for ok, _ in work.gates] == [True]


def test_req685_fixer_setup_fails(work):
    C.repos["db"].update(gate_setup="false", fix_command="touch fixed")
    work.act = _write("b.txt", "b\n")
    work.go()
    assert "t-1: fix command failed (gate_setup failed)" in work.logs
    assert len(work.gates) == 1  # the run reached the attempt gate
    assert work.st["attempts"] == 0 and not work.st.get("labels")


def _gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def test_req685_fixer_timeout(work):
    C.general["timeout_s"] = 1
    C.repos["db"]["fix_command"] = "echo $$ > p1; sleep 30 & echo $! > p2; wait"
    work.act = _write("b.txt", "b\n")
    work.go()
    assert "t-1: fix command failed (timed out)" in work.logs
    assert "Fix command failed (timed out)" in work.st["history"]
    assert "b.txt" in work.files()  # the run still committed
    assert [ok for ok, _ in work.gates] == [True]  # and reached the attempt gate
    pids = [int((work.repo / n).read_text()) for n in ("p1", "p2")]
    deadline = time.monotonic() + 5
    while not all(_gone(p) for p in pids) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert all(_gone(p) for p in pids)


def test_req685_failing_fixer_counts_no_attempt_sets_no_label(work):
    C.repos["db"]["fix_command"] = "exit 1"
    work.act = _write("b.txt", "b\n")
    work.go()
    assert "t-1: fix command failed (exit 1)" in work.logs
    assert [ok for ok, _ in work.gates] == [True]
    assert work.st["attempts"] == 0
    assert not work.st.get("labels")
    assert not any("needs-human" in str(v) for k, v in work.st.items() if k != "history")


def test_req684_fixer_writes_no_gate_record(work, monkeypatch):
    C.repos["db"]["fix_command"] = "touch fixed"
    work.act = _write("b.txt", "b\n")
    journal_stages: list[str] = []
    real_journal = gates.journal_gate
    monkeypatch.setattr(
        gates,
        "journal_gate",
        lambda **f: (journal_stages.append(f.get("stage", "")), real_journal(**f))[1],
    )
    snaps: list[tuple[str, int]] = []
    real_fix = app_gitops.run_fix

    def spy(db, path, ticket):
        snaps.append((json.dumps(work.st, sort_keys=True), len(journal_stages)))
        out = real_fix(db, path, ticket)
        snaps.append((json.dumps(work.st, sort_keys=True), len(journal_stages)))
        return out

    monkeypatch.setattr("beads_orch.app.kinds.work.run_fix", spy)
    work.go()
    assert len(snaps) == 2 and snaps[0] == snaps[1]  # the fixer recorded nothing
    assert "fixed" in work.files()
    assert set(journal_stages) <= {"attempt"}  # only the attempt gate's own line
    assert "touch fixed" not in json.dumps(work.st)
    assert (work.st.get("last_gate") or {}).get("command", "") != "touch fixed"


@pytest.mark.parametrize("configured", [False, True])
def test_req684_command_only_from_orch_toml(work, monkeypatch, configured):
    work.issue["description"] = "fix_command: touch pwned"
    work.issue["metadata"] = {"test": "git diff --quiet HEAD"}
    work.result = {"status": "done", "fix_command": "touch pwned", "summary": "touch pwned"}
    if configured:
        C.repos["db"]["fix_command"] = "touch ran"
    commands: list[str] = []
    real_once = gate_adapter.stage_run

    def spy(db, path, setup, command, *a, **k):
        commands.append(command)
        return real_once(db, path, setup, command, *a, **k)

    monkeypatch.setattr(gate_adapter, "stage_run", spy)
    work.act = _write("b.txt", "b\n")
    work.go()
    assert not (work.repo / "pwned").exists()
    assert ("ran" in work.files()) is configured
    assert not any("pwned" in c for c in commands)
    if not configured:
        assert "touch ran" not in commands and not any("fix command" in m for m in work.logs)


def test_req684_unresolved_merge_skips_fixer(run, monkeypatch):  # noqa: F811
    run.mode = "leave"
    fixer = "echo ran >> a.py; touch fixed"
    monkeypatch.setattr(gitops.C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)  # read by gatebackends
    monkeypatch.setattr(gitops.C, "repos", {"db": {"fix_command": fixer}}, raising=False)
    run.go()
    assert run.failed == ["base merge not resolved: a.py"]
    assert not (run.wt / "fixed").exists()
    assert "ran" not in (run.wt / "a.py").read_text()
