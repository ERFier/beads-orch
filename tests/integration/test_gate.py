from __future__ import annotations

import os
import subprocess

import pytest

from beads_orch.gitops import gate_script
from tests.unit.test_gate import _gate_env, _git, _issue


def test_setup_with_comment_and_env(tmp_path):
    code, status = run(tmp_path, "export A=1 # comment", 'false || true; test "$A" = 1')
    assert code == 0
    assert status == ""


def test_failed_setup_skips_command(tmp_path):
    code, status = run(tmp_path, "false", "touch marker")
    assert code == 1
    assert status == "setup"
    assert not (tmp_path / "marker").exists()


def test_setup_function_status(tmp_path):
    code, status = run(tmp_path, "exit_with() { return 3; }; exit_with", "true")
    assert code == 3
    assert status == "setup"


@pytest.mark.parametrize("command", ["|| true", "&& true", "}"])
def test_hostile_command_fails(tmp_path, command):
    code, _ = run(tmp_path, "true", command)
    assert code != 0


def test_trailing_backslash_setup(tmp_path):
    code, _ = run(tmp_path, "true \\", "touch marker")
    assert code != 0
    assert not (tmp_path / "marker").exists()


# --- run_gate / status file ---

import tempfile  # noqa: E402

from beads_orch import gitops  # noqa: E402


def test_run_gate_setup_composes_and_passes(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "export A=1")
    seen = []
    real = gitops.sh

    def spy(argv, **kw):
        seen.append(argv)
        return real(argv, **kw)

    monkeypatch.setattr(gitops, "sh", spy)
    cmd = 'test "$A" = 1'
    assert gitops.run_gate("r", _issue(cmd), tmp_path) == (True, "", "code")
    assert seen[0][-1] == gate_script("export A=1", cmd)


def test_run_gate_setup_failure_is_env_and_file_removed(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "false")
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    ok, why, kind = gitops.run_gate("r", _issue("true"), tmp_path)
    assert (ok, kind) == (False, "env")
    assert why.startswith("gate setup failed (exit 1)")
    assert not list(tmp_path.glob("orch-gate-status-*"))


def test_run_gate_command_failure_after_setup_is_code(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "true")
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    ok, why, kind = gitops.run_gate("r", _issue("false"), tmp_path)
    assert (ok, kind) == (False, "code")
    assert why.startswith("Acceptance gate failed")
    assert not list(tmp_path.glob("orch-gate-status-*"))


# --- gate shell ---

import shutil  # noqa: E402


def test_run_gate_uses_configured_gate_shell(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "export A=1")
    bash = shutil.which("bash")
    monkeypatch.setattr(gitops.C, "gate_shell", [bash, "-lc"], raising=False)
    seen = []
    real = gitops.sh

    def spy(argv, **kw):
        seen.append(argv)
        return real(argv, **kw)

    monkeypatch.setattr(gitops, "sh", spy)
    assert gitops.run_gate("r", _issue('test "$A" = 1'), tmp_path) == (True, "", "code")
    assert seen == [[bash, "-lc", gate_script("export A=1", 'test "$A" = 1')]]


# ---- gate reuse (ADR-0013 Decisions 2 and 6)

from beads_orch.config import C  # noqa: E402


@pytest.fixture
def repo(tmp_path):
    p = tmp_path / "wt"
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
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    return C.repos["db"]


def test_gate_tree_matches_write_tree_and_keeps_index(repo):
    (repo / "new.txt").write_text("n\n")
    (repo / "a.txt").write_text("changed\n")
    before = _git(repo, "diff", "--cached", "--name-only")
    tree = gitops.gate_tree(str(repo))
    assert _git(repo, "diff", "--cached", "--name-only") == before == ""
    _git(repo, "add", "-A")
    assert tree == _git(repo, "write-tree")


def test_gate_tree_none_outside_git(tmp_path):
    d = tmp_path / "plain"
    d.mkdir()
    assert gitops.gate_tree(str(d)) is None


def test_gate_tree_none_when_add_fails(repo, monkeypatch):
    real = gitops.sh

    def fake(cmd, **kw):
        if cmd[:2] == ["git", "add"]:
            return subprocess.CompletedProcess(cmd, 1, "", "boom")
        return real(cmd, **kw)

    monkeypatch.setattr(gitops, "sh", fake)
    assert gitops.gate_tree(str(repo)) is None


def test_gate_tree_none_when_write_tree_fails(repo, monkeypatch):
    real = gitops.sh

    def fake(cmd, **kw):
        if cmd[:2] == ["git", "write-tree"]:
            return subprocess.CompletedProcess(cmd, 1, "", "boom")
        return real(cmd, **kw)

    monkeypatch.setattr(gitops, "sh", fake)
    assert gitops.gate_tree(str(repo)) is None


def test_green_run_writes_record_then_skips(repo, cfg, monkeypatch):
    calls = _gate_calls(monkeypatch)
    st: dict = {}
    assert gitops.run_gate("db", _issue(), str(repo), st=st) == (True, "", "code")
    assert len(calls) == 1
    rec = st["gate_ok"]
    assert rec["commit"] == "" and rec["rerun"] is False and rec["command"] == "true"
    gitops.note_gate_commit(st, str(repo))
    head = _git(repo, "rev-parse", "HEAD")
    assert rec["commit"] == head
    gitops.note_gate_commit(st, str(repo))  # a filled record is not rewritten
    assert rec["commit"] == head
    assert gitops.run_gate("db", _issue(), str(repo), st=st) == (True, "", "code")
    assert len(calls) == 1


def test_skip_logs_commit(repo, cfg, monkeypatch):
    logged = []
    monkeypatch.setattr(gitops, "log", logged.append)
    st = {}
    gitops.run_gate("db", _issue(), str(repo), st=st)
    st["gate_ok"]["commit"] = "abc123"
    gitops.run_gate("db", _issue(), str(repo), st=st)
    assert logged == ["t-1: gate skipped, passed on abc123 with the same tree and command"]


def test_without_st_neither_skips_nor_records(repo, cfg, monkeypatch):
    calls = _gate_calls(monkeypatch)
    gitops.run_gate("db", _issue(), str(repo))
    gitops.run_gate("db", _issue(), str(repo))
    assert len(calls) == 2


@pytest.mark.parametrize(
    "bad",
    [None, "x", {"tree": "t"}, {"fingerprint": "f"}, {"tree": 7, "fingerprint": 7}],
)
def test_unusable_record_runs_gate(repo, cfg, monkeypatch, bad):
    calls = _gate_calls(monkeypatch)
    st = {} if bad is None else {"gate_ok": bad}
    assert gitops.run_gate("db", _issue(), str(repo), st=st)[0] is True
    assert len(calls) == 1
    assert st["gate_ok"]["tree"]


def test_switch_off_runs_but_records(repo, cfg, monkeypatch):
    cfg["reuse_gate_results"] = False
    calls = _gate_calls(monkeypatch)
    st: dict = {}
    gitops.run_gate("db", _issue(), str(repo), st=st)
    gitops.run_gate("db", _issue(), str(repo), st=st)
    assert len(calls) == 2 and st["gate_ok"]["tree"]


def test_tree_failure_runs_gate_without_record(repo, cfg, monkeypatch):
    monkeypatch.setattr(gitops, "gate_tree", lambda path: None)
    calls = _gate_calls(monkeypatch)
    st: dict = {}
    assert gitops.run_gate("db", _issue(), str(repo), st=st)[0] is True
    assert len(calls) == 1 and "gate_ok" not in st


def test_failed_run_keeps_older_record(repo, cfg):
    st: dict = {}
    gitops.run_gate("db", _issue(), str(repo), st=st)
    before = dict(st["gate_ok"])
    (repo / "b.txt").write_text("b\n")
    assert gitops.run_gate("db", _issue("false"), str(repo), st=st)[0] is False
    assert st["gate_ok"] == before


def test_gate_artefact_at_attempt_writes_no_record(repo, cfg):
    st: dict = {}
    assert gitops.run_gate("db", _issue("touch artefact.txt"), str(repo), st=st)[0] is True
    assert "gate_ok" not in st


def test_merge_requires_tree_equal_head_tree(repo, cfg, monkeypatch):
    calls = _gate_calls(monkeypatch)
    st: dict = {}
    (repo / "dirty.txt").write_text("d\n")  # tree differs from HEAD^{tree}
    assert gitops.run_gate("db", _issue(), str(repo), merge=True, st=st)[0] is True
    assert "gate_ok" not in st
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "c")
    assert gitops.run_gate("db", _issue(), str(repo), merge=True, st=st)[0] is True
    assert st["gate_ok"]["commit"] == _git(repo, "rev-parse", "HEAD")
    assert gitops.run_gate("db", _issue(), str(repo), merge=True, st=st)[0] is True
    assert len(calls) == 2


def test_head_empty_without_repo(tmp_path):
    d = tmp_path / "plain"
    d.mkdir()
    st = {"gate_ok": {"commit": ""}}
    gitops.note_gate_commit(st, str(d))
    assert st["gate_ok"]["commit"] == ""
    gitops.note_gate_commit({"gate_ok": "x"}, str(d))  # malformed: no exception


# --- rerun (ADR-0013 Decision 3) ---


def test_timeout_real_process_keeps_output(monkeypatch):
    import time

    monkeypatch.setattr(gitops.C, "repos", {"r": {}}, raising=False)
    monkeypatch.setattr(gitops.C, "general", {"timeout_s": 10}, raising=False)
    monkeypatch.setattr(gitops.C, "gate_shell", ["bash", "-c"], raising=False)
    t0 = time.monotonic()
    ok, why, kind = gitops._execute_gate("r", "echo MARK; sleep 60", ".")[:3]
    assert time.monotonic() - t0 < 30
    assert (ok, kind) == (False, "code") and "MARK" in why and "after 10 s" in why


# --- flaky recording (ADR-0013 Decision 4, REQ-51) ---


def run(tmp_path, setup, command):
    status = tmp_path / "status"
    status.write_text("")
    env = {**os.environ, "ORCH_GATE_STATUS": str(status)}
    r = subprocess.run(
        ["bash", "-lc", gate_script(setup, command)], cwd=tmp_path, env=env, capture_output=True
    )
    return r.returncode, status.read_text()


def _gate_calls(monkeypatch):
    """Spy on gate-shell runs only."""
    calls = []
    real = gitops.sh

    def spy(cmd, **kw):
        if cmd[0] == "bash":
            calls.append(cmd)
        return real(cmd, **kw)

    monkeypatch.setattr(gitops, "sh", spy)
    return calls
