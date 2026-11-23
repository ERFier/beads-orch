"""REQ-48 (a), REQ-49, REQ-50: the single gate rerun with the operator's own command.

Unit cases spy on `subprocess.Popen` (and `gitops.sh`) around a direct `gates.run_gate` call on
a temporary git repo; flow cases run the real `orch` against the fakes with a gate that fails on
its first call only (`<tmp>/once` lives outside the worktree).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from beads_orch.app import gate as gates
from beads_orch.app.agents import Part
from beads_orch.app.kinds import common as kinds
from beads_orch.app.kinds import work
from beads_orch.platform import util
from beads_orch.platform.config import C

pytestmark = pytest.mark.component("gate")

POSIX = pytest.mark.skipif(sys.platform == "win32", reason="POSIX only")


def _git(path, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@e", *args],
        cwd=path,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    p = tmp_path / "r"
    p.mkdir()
    _git(p, "init", "-q")
    (p / "a.txt").write_text("a\n")
    _git(p, "add", "a.txt")
    _git(p, "commit", "-qm", "init")
    return p


@pytest.fixture
def cfg(monkeypatch):
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "tools", {}, raising=False)
    monkeypatch.setattr(C, "repos", {"db": {"gate_rerun": "RERUN"}}, raising=False)
    return C.repos["db"]


def _issue(cmd):
    return {"id": "t-1", "description": f"TEST: {cmd}"}


def _once_fail(tmp_path, name="once"):
    return f"test -f {tmp_path}/{name} || {{ touch {tmp_path}/{name}; exit 1; }}"


def _popen_spy(monkeypatch):
    """Record every gate-shell Popen as (argv, env); other subprocesses pass through."""
    calls = []
    real = subprocess.Popen

    class Spy(real):
        def __init__(self, args, *a, **kw):
            if isinstance(args, (list, tuple)) and args and os.path.basename(args[0]) == "bash":
                calls.append((list(args), kw.get("env")))
            super().__init__(args, *a, **kw)

    monkeypatch.setattr(subprocess, "Popen", Spy)
    return calls


# ------------------------------------------------------------------ REQ-49 (a): flow


def _set_toolkit_keys(ws, keys):
    path = ws.root / "sys" / "orch.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            'require_approval = true\ntest_command = "true"',
            "require_approval = true\n" + keys,
        ),
        encoding="utf-8",
    )


def _docs_ticket(ws, test_line):
    return ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "-d",
        f"TEST: {test_line}",
        "-p",
        "1",
    )["id"]


def _state_ticket(ws, tid):
    f = ws.sys / ".orchestra" / "state.json"
    return json.loads(f.read_text()).get("tickets", {}).get(f"csaf-toolkit:{tid}")


# ------------------------------------------------------------------ REQ-49 (b)


@POSIX
def test_req49_b_rerun_argv_is_the_operators_command_only(repo, cfg, tmp_path, monkeypatch):
    cfg["gate_rerun"] = "pytest --lf"
    calls = _popen_spy(monkeypatch)
    evil = "tests/test_x.py::test_y FAILED --deselect z $(touch pwned)"
    ok, why, kind = gates.run_gate("db", _issue(f"echo '{evil}'; exit 1"), str(repo))
    assert (ok, kind) == (False, "code")
    assert len(calls) == 2
    assert calls[1][0][1:] == ["-lc", "pytest --lf"]
    assert "pwned" not in " ".join(calls[1][0]) and "deselect" not in " ".join(calls[1][0])
    assert not (repo / "pwned").exists()
    assert not any(p.name == "pwned" for p in tmp_path.rglob("pwned"))


# ------------------------------------------------------------------ REQ-49 (c)


def test_req49_c_no_gate_rerun_runs_once(repo, cfg, monkeypatch):
    del cfg["gate_rerun"]
    calls = _popen_spy(monkeypatch)
    ok, _, kind = gates.run_gate("db", _issue("exit 1"), str(repo))
    assert (ok, kind) == (False, "code") and len(calls) == 1


@POSIX
def test_req49_c_setup_failure_is_not_rerun(repo, cfg, monkeypatch):
    cfg["gate_setup"] = "false"
    calls = _popen_spy(monkeypatch)
    ok, why, kind = gates.run_gate("db", _issue("true"), str(repo))
    assert (ok, kind) == (False, "env") and len(calls) == 1
    assert "gate setup failed" in why


@POSIX
def test_req49_c_command_not_found_line_is_not_rerun(repo, cfg, monkeypatch):
    calls = _popen_spy(monkeypatch)
    ok, _, kind = gates.run_gate(
        "db", _issue("echo 'bash: foo: command not found' >&2; exit 1"), str(repo)
    )
    assert (ok, kind) == (False, "env") and len(calls) == 1


@POSIX
def test_req49_c_exit_127_is_not_rerun(repo, cfg, monkeypatch):
    calls = _popen_spy(monkeypatch)
    ok, _, kind = gates.run_gate("db", _issue("exit 127"), str(repo))
    assert (ok, kind) == (False, "env") and len(calls) == 1


@POSIX
def test_req49_c_timeout_is_not_rerun(repo, cfg, monkeypatch):
    monkeypatch.setattr(C, "general", {"timeout_s": 1})
    calls = _popen_spy(monkeypatch)
    ok, why, kind = gates.run_gate("db", _issue("sleep 30"), str(repo))
    assert (ok, kind) == (False, "code") and len(calls) == 1
    assert "timed out" in why and "Rerun" not in why


# ------------------------------------------------------------------ REQ-49 (d)


@POSIX
def test_req49_d_setup_status_written_by_gate_is_env_without_rerun(repo, cfg, monkeypatch):
    cfg["gate_setup"] = "true"
    calls = _popen_spy(monkeypatch)
    ok, _, kind = gates.run_gate(
        "db", _issue('printf setup > "$ORCH_GATE_STATUS"; exit 1'), str(repo)
    )
    assert (ok, kind) == (False, "env") and len(calls) == 1


# ------------------------------------------------------------------ REQ-49 (e)


@POSIX
def test_req49_e_status_path_differs_and_first_is_gone(repo, cfg, monkeypatch):
    cfg["gate_setup"] = "true"
    seen = []
    real = util.sh

    def spy(argv, **kw):
        if argv[0] == "bash":
            p = kw["extra_env"]["ORCH_GATE_STATUS"]
            seen.append((p, [q for q, _ in seen if os.path.exists(q)]))
        return real(argv, **kw)

    monkeypatch.setattr(util, "sh", spy)
    ok, _, _ = gates.run_gate("db", _issue("exit 1"), str(repo))
    assert not ok and len(seen) == 2
    assert seen[0][0] != seen[1][0]
    assert seen[1][1] == []  # the first path did not exist when the rerun started
    assert not os.path.exists(seen[0][0]) and not os.path.exists(seen[1][0])


# ------------------------------------------------------------------ REQ-49 (f)


@POSIX
def test_req49_f_rerun_exit_5_is_failure_and_counts_attempt(repo, cfg):
    cfg["gate_rerun"] = "exit 5"
    ok, why, kind = gates.run_gate("db", _issue("exit 1"), str(repo))
    assert (ok, kind) == (False, "code") and "Rerun failed (exit 5)" in why


# ------------------------------------------------------------------ REQ-50


@POSIX
def test_req50_a_reason_keeps_both_end_markers_and_is_bounded(repo, cfg):
    cfg["gate_rerun"] = "printf S%s 2; head -c 9996 /dev/zero | tr '\\0' y; printf E%s 2; exit 1"
    first = "printf S%s 1; head -c 9996 /dev/zero | tr '\\0' x; printf E%s 1; exit 1"
    ok, why, kind = gates.run_gate("db", _issue(first), str(repo))
    assert (ok, kind) == (False, "code")
    assert "E1" in why and "E2" in why
    assert "S1" not in why and "S2" not in why
    assert "Rerun failed (" in why
    body = why.split("\n", 1)[1]  # the first line repeats the command, which contains x and y
    assert body.count("x") + body.count("y") <= 2400


@POSIX
def test_req50_b_rerun_timeout_names_the_command(repo, cfg, monkeypatch):
    cfg["gate_rerun"] = "sleep 60"
    monkeypatch.setattr(C, "general", {"timeout_s": 3})
    ok, why, kind = gates.run_gate("db", _issue(f"test -e {repo}/.git && exit 1"), str(repo))
    assert (ok, kind) == (False, "code")
    assert "Rerun timed out (" in why and "sleep 60" in why


# ------------------------------------------------------------------ REQ-48 (a)


@POSIX
def test_req48_a_pass_on_rerun_writes_no_record_and_next_gate_runs(repo, cfg, tmp_path):
    cfg["gate_rerun"] = "true"
    counter = tmp_path / "count"
    cmd = f"echo run >> {counter}; {_once_fail(tmp_path)}"
    st = {}
    assert gates.run_gate("db", _issue(cmd), str(repo), st=st) == (True, "", "code")
    assert "gate_ok" not in st
    assert len(counter.read_text().splitlines()) == 1
    assert gates.run_gate("db", _issue(cmd), str(repo), st=st) == (True, "", "code")
    assert len(counter.read_text().splitlines()) == 2  # same tree, not skipped
    assert "gate_ok" in st


# ------------------------------------------------------------------ attempt check (ADR-0040)


@POSIX
def test_req49_g_check_failure_starts_no_rerun(repo, cfg, monkeypatch):
    cfg["attempt_check_command"] = "false"
    calls = _popen_spy(monkeypatch)
    ok, why, kind = gates.run_gate("db", _issue("true"), str(repo))
    assert (ok, kind) == (False, "code") and why.startswith("Attempt check failed (")
    assert len(calls) == 1


@POSIX
def test_req49_h_command_failure_after_passing_check_reruns_once(repo, cfg, tmp_path, monkeypatch):
    cfg["attempt_check_command"] = "true"
    cfg["gate_rerun"] = "true"
    calls = _popen_spy(monkeypatch)
    ok, _, kind = gates.run_gate("db", _issue(_once_fail(tmp_path)), str(repo))
    assert (ok, kind) == (True, "code")
    assert len(calls) == 2
    assert calls[1][0][1:] == ["-lc", "true"]


@POSIX
def test_req237_c_merge_gate_writing_check_is_an_ordinary_failure_with_one_rerun(
    repo, cfg, monkeypatch
):
    cfg["gate_setup"] = "true"
    cfg["gate_rerun"] = "true"
    cfg["test_command"] = 'printf check > "$ORCH_GATE_STATUS"; exit 1'
    calls = _popen_spy(monkeypatch)
    ok, why, kind = gates.run_gate("db", {"id": "t-1"}, str(repo), merge=True)
    assert (ok, kind) == (True, "code") and why == ""
    assert len(calls) == 2


@POSIX
def test_req237_e_check_failure_counts_exactly_one_attempt(repo, cfg, monkeypatch):
    cfg["attempt_check_command"] = "true"
    cfg["gate_rerun"] = "true"
    calls = _popen_spy(monkeypatch)
    st = {"attempts": 0, "history": []}
    s = {"tickets": {"db:t-1": st}}
    i = _issue('printf check > "$ORCH_GATE_STATUS"; exit 1')
    monkeypatch.setattr("beads_orch.app.kinds.common._select_tool", lambda *a, **k: "fake")
    monkeypatch.setattr("beads_orch.app.kinds.rank._select_tool", lambda *a, **k: "fake")
    monkeypatch.setattr("beads_orch.app.kinds.work.ticket_worktree", lambda *a: (str(repo), "b"))
    monkeypatch.setattr("beads_orch.app.kinds.common.set_status", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.set_status", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.set_status", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.set_status", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.set_status", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.review.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.plan.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.answer.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.rank.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.work.ticket_base", lambda *a: "main")
    monkeypatch.setattr("beads_orch.app.kinds.review.ticket_base", lambda *a: "main")
    monkeypatch.setattr("beads_orch.app.kinds.plan.ticket_base", lambda *a: "main")
    monkeypatch.setattr("beads_orch.app.kinds.work.resolution_of", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.resolution_of", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.sync_with_base", lambda *a, **k: True)
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.reference_lease", lambda *a, **k: nullcontext(("/snap", []))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.reference_lease", lambda *a, **k: nullcontext(("/snap", []))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.reference_lease", lambda *a, **k: nullcontext(("/snap", []))
    )
    monkeypatch.setattr("beads_orch.app.kinds.common.render", lambda *a, **k: "p")
    monkeypatch.setattr("beads_orch.app.kinds.rank.render", lambda *a, **k: "p")
    monkeypatch.setattr("beads_orch.app.kinds.summary.render", lambda *a, **k: "p")
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.render_parts", lambda *a, **k: [Part("", "role-prompt", "p")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.render_parts", lambda *a, **k: [Part("", "role-prompt", "p")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.render_parts", lambda *a, **k: [Part("", "role-prompt", "p")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.render_parts", lambda *a, **k: [Part("", "role-prompt", "p")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.ticket_context_parts", lambda *a, **k: [Part("", "ticket", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.ticket_context_parts", lambda *a, **k: [Part("", "ticket", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.ticket_context_parts", lambda *a, **k: [Part("", "ticket", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.ticket_context_parts", lambda *a, **k: [Part("", "ticket", "")]
    )
    monkeypatch.setattr(kinds, "ticket_context", lambda *a: "")
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr("beads_orch.app.kinds.common.route_questions", lambda *a: False)
    monkeypatch.setattr("beads_orch.app.kinds.work.route_questions", lambda *a: False)
    monkeypatch.setattr("beads_orch.app.kinds.common.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.work.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.review.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.plan.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.answer.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.rank.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr(
        "beads_orch.app.kinds.common._questions",
        lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work._questions",
        lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan._questions",
        lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer._questions",
        lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
    )
    monkeypatch.setattr("beads_orch.app.kinds.work.unresolved_merge", lambda *a: [])
    monkeypatch.setattr("beads_orch.app.kinds.work.unmerged_paths", lambda *a: [])
    monkeypatch.setattr("beads_orch.app.kinds.work.commit_all", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.commit_subject", lambda *a, **k: "s")
    monkeypatch.setattr("beads_orch.app.kinds.work.commit_body", lambda *a: "b")
    monkeypatch.setattr("beads_orch.app.kinds.work.ensure_base", lambda *a, **k: ("ok", []))
    monkeypatch.setattr("beads_orch.app.kinds.review.ensure_base", lambda *a, **k: ("ok", []))
    monkeypatch.setattr(kinds, "escalate", lambda *a: pytest.fail("escalated after one attempt"))
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.emit", lambda *a, **k: pytest.fail("ticket_done emitted")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.emit", lambda *a, **k: pytest.fail("ticket_done emitted")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.delegate.emit", lambda *a, **k: pytest.fail("ticket_done emitted")
    )
    work.process_work("db", i, "w", {"kind": "work"}, s)
    assert st["attempts"] == 1
    assert st["history"][-1].startswith("Attempt with w: Attempt check failed (")
    assert len(calls) == 1  # no rerun
    assert "gate_ok" not in st


def _scope_run(repo, tmp_path, monkeypatch, scope, st):
    """One merge gate on `repo`; returns (result, journal scopes, ORCH_GATE_SCOPE values)."""
    seen: list[dict] = []
    monkeypatch.setattr(gates, "journal_run", lambda run, **kw: seen.append(kw))
    out = tmp_path / "scopes"
    out.unlink(missing_ok=True)
    cmd = f'echo "$ORCH_GATE_SCOPE" >> {out}'
    C.repos["db"]["test_command"] = cmd
    C.repos["db"]["standalone_test_command"] = cmd
    res = gates.run_gate("db", {"id": "t-1"}, repo, merge=True, st=st, scope=scope)
    ran = out.read_text().split() if out.exists() else []
    return res, [(k["stage"], k["scope"]) for k in seen], ran


@POSIX
def test_req748_standalone_merge_runs_scoped_and_is_not_reused_by_full(
    repo, cfg, tmp_path, monkeypatch
):
    st: dict = {}
    res, journaled, ran = _scope_run(repo, tmp_path, monkeypatch, "standalone", st)
    assert res[0] is True
    assert ran == ["standalone"] and journaled == [("merge", "standalone")]
    again, journaled, ran = _scope_run(repo, tmp_path, monkeypatch, "full", st)
    assert again[0] is True
    assert ran == ["full"] and journaled == [("merge", "full")]
