"""REQ-48 (a), REQ-49, REQ-50: the single gate rerun with the operator's own command.

Unit cases spy on `subprocess.Popen` (and `gitops.sh`) around a direct `gitops.run_gate` call on
a temporary git repo; flow cases run the real `orch` against the fakes with a gate that fails on
its first call only (`<tmp>/once` lives outside the worktree).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from beads_orch import gitops
from beads_orch.config import C

e2e = pytest.mark.e2e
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


@e2e
def test_req49_a_first_call_failure_passes_on_rerun_in_attempt_and_merge(workspace, tmp_path):
    ws = workspace()
    _set_toolkit_keys(
        ws, f'test_command = "{_once_fail(tmp_path, "merge-once")}"\ngate_rerun = "true"'
    )
    tid = _docs_ticket(ws, _once_fail(tmp_path, "attempt-once"))
    ws.orch("run", "--once")
    assert (tmp_path / "attempt-once").exists()
    i = ws.issues("csaf-toolkit")[tid]
    assert "ready-to-merge" in i["labels"] and i["status"] != "closed"
    st = _state_ticket(ws, tid)
    assert st["attempts"] == 0 and not any("Attempt with" in h for h in st["history"])
    branch = _git(ws.root / "csaf-toolkit", "branch", "--list", f"*{tid}*")
    assert branch
    assert _git(ws.root / "csaf-toolkit", "log", "--oneline", "develop.." + branch.split()[-1])

    assert not (tmp_path / "merge-once").exists()
    out = ws.orch("approve", tid)
    assert (tmp_path / "merge-once").exists()
    assert "merged into" in out
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"
    assert _state_ticket(ws, tid)["attempts"] == 0


# ------------------------------------------------------------------ REQ-49 (b)


@POSIX
def test_req49_b_rerun_argv_is_the_operators_command_only(repo, cfg, tmp_path, monkeypatch):
    cfg["gate_rerun"] = "pytest --lf"
    calls = _popen_spy(monkeypatch)
    evil = "tests/test_x.py::test_y FAILED --deselect z $(touch pwned)"
    ok, why, kind = gitops.run_gate("db", _issue(f"echo '{evil}'; exit 1"), str(repo))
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
    ok, _, kind = gitops.run_gate("db", _issue("exit 1"), str(repo))
    assert (ok, kind) == (False, "code") and len(calls) == 1


@POSIX
def test_req49_c_setup_failure_is_not_rerun(repo, cfg, monkeypatch):
    cfg["gate_setup"] = "false"
    calls = _popen_spy(monkeypatch)
    ok, why, kind = gitops.run_gate("db", _issue("true"), str(repo))
    assert (ok, kind) == (False, "env") and len(calls) == 1
    assert "gate setup failed" in why


@POSIX
def test_req49_c_command_not_found_line_is_not_rerun(repo, cfg, monkeypatch):
    calls = _popen_spy(monkeypatch)
    ok, _, kind = gitops.run_gate(
        "db", _issue("echo 'bash: foo: command not found' >&2; exit 1"), str(repo)
    )
    assert (ok, kind) == (False, "env") and len(calls) == 1


@POSIX
def test_req49_c_exit_127_is_not_rerun(repo, cfg, monkeypatch):
    calls = _popen_spy(monkeypatch)
    ok, _, kind = gitops.run_gate("db", _issue("exit 127"), str(repo))
    assert (ok, kind) == (False, "env") and len(calls) == 1


@POSIX
def test_req49_c_timeout_is_not_rerun(repo, cfg, monkeypatch):
    monkeypatch.setattr(C, "general", {"timeout_s": 1})
    calls = _popen_spy(monkeypatch)
    ok, why, kind = gitops.run_gate("db", _issue("sleep 30"), str(repo))
    assert (ok, kind) == (False, "code") and len(calls) == 1
    assert "timed out" in why and "Rerun" not in why


# ------------------------------------------------------------------ REQ-49 (d)


@POSIX
def test_req49_d_setup_status_written_by_gate_is_env_without_rerun(repo, cfg, monkeypatch):
    cfg["gate_setup"] = "true"
    calls = _popen_spy(monkeypatch)
    ok, _, kind = gitops.run_gate(
        "db", _issue('printf setup > "$ORCH_GATE_STATUS"; exit 1'), str(repo)
    )
    assert (ok, kind) == (False, "env") and len(calls) == 1


# ------------------------------------------------------------------ REQ-49 (e)


@POSIX
def test_req49_e_status_path_differs_and_first_is_gone(repo, cfg, monkeypatch):
    cfg["gate_setup"] = "true"
    seen = []
    real = gitops.sh

    def spy(argv, **kw):
        if argv[0] == "bash":
            p = kw["extra_env"]["ORCH_GATE_STATUS"]
            seen.append((p, [q for q, _ in seen if os.path.exists(q)]))
        return real(argv, **kw)

    monkeypatch.setattr(gitops, "sh", spy)
    ok, _, _ = gitops.run_gate("db", _issue("exit 1"), str(repo))
    assert not ok and len(seen) == 2
    assert seen[0][0] != seen[1][0]
    assert seen[1][1] == []  # the first path did not exist when the rerun started
    assert not os.path.exists(seen[0][0]) and not os.path.exists(seen[1][0])


# ------------------------------------------------------------------ REQ-49 (f)


@POSIX
def test_req49_f_rerun_exit_5_is_failure_and_counts_attempt(repo, cfg):
    cfg["gate_rerun"] = "exit 5"
    ok, why, kind = gitops.run_gate("db", _issue("exit 1"), str(repo))
    assert (ok, kind) == (False, "code") and "Rerun failed (exit 5)" in why


@e2e
def test_req49_f_rerun_failure_counts_attempt_in_flow(workspace):
    ws = workspace()
    _set_toolkit_keys(ws, 'test_command = "true"\ngate_rerun = "exit 5"')
    tid = _docs_ticket(ws, "exit 1")
    ws.orch("run", "--once")
    st = _state_ticket(ws, tid)
    assert st["attempts"] >= 1
    assert "ready-to-merge" not in ws.issues("csaf-toolkit")[tid]["labels"]


# ------------------------------------------------------------------ REQ-50


@POSIX
def test_req50_a_reason_keeps_both_end_markers_and_is_bounded(repo, cfg):
    cfg["gate_rerun"] = "printf S%s 2; head -c 9996 /dev/zero | tr '\\0' y; printf E%s 2; exit 1"
    first = "printf S%s 1; head -c 9996 /dev/zero | tr '\\0' x; printf E%s 1; exit 1"
    ok, why, kind = gitops.run_gate("db", _issue(first), str(repo))
    assert (ok, kind) == (False, "code")
    assert "E1" in why and "E2" in why
    assert "S1" not in why and "S2" not in why
    assert "Rerun failed (" in why
    body = why.split("\n", 1)[1]  # the first line repeats the command, which contains x and y
    assert body.count("x") + body.count("y") <= 2400


@POSIX
def test_req50_b_rerun_timeout_names_the_command(repo, cfg, monkeypatch):
    cfg["gate_rerun"] = "sleep 30"
    monkeypatch.setattr(C, "general", {"timeout_s": 1})
    ok, why, kind = gitops.run_gate("db", _issue(f"test -e {repo}/.git && exit 1"), str(repo))
    assert (ok, kind) == (False, "code")
    assert "Rerun timed out (" in why and "sleep 30" in why


@e2e
def test_req50_c_history_entry_is_at_most_1500_characters(workspace):
    ws = workspace()
    _set_toolkit_keys(
        ws,
        'test_command = "true"\ngate_rerun = "head -c 9000 /dev/zero | tr \'\\\\0\' y; exit 1"',
    )
    tid = _docs_ticket(ws, "head -c 9000 /dev/zero | tr '\\0' x; exit 1")
    ws.orch("run", "--once")
    st = _state_ticket(ws, tid)
    entries = [h for h in st["history"] if h.startswith("Attempt with")]
    assert entries
    for e in entries:
        assert len(e.split(": ", 1)[1]) <= 1500


# ------------------------------------------------------------------ REQ-48 (a)


@POSIX
def test_req48_a_pass_on_rerun_writes_no_record_and_next_gate_runs(repo, cfg, tmp_path):
    cfg["gate_rerun"] = "true"
    counter = tmp_path / "count"
    cmd = f"echo run >> {counter}; {_once_fail(tmp_path)}"
    st = {}
    assert gitops.run_gate("db", _issue(cmd), str(repo), st=st) == (True, "", "code")
    assert "gate_ok" not in st
    assert len(counter.read_text().splitlines()) == 1
    assert gitops.run_gate("db", _issue(cmd), str(repo), st=st) == (True, "", "code")
    assert len(counter.read_text().splitlines()) == 2  # same tree, not skipped
    assert "gate_ok" in st
