from __future__ import annotations

import os
import subprocess

import pytest

from beads_orch.gitops import gate_script


def run(tmp_path, setup, command):
    status = tmp_path / "status"
    status.write_text("")
    env = {**os.environ, "ORCH_GATE_STATUS": str(status)}
    r = subprocess.run(
        ["bash", "-lc", gate_script(setup, command)], cwd=tmp_path, env=env, capture_output=True
    )
    return r.returncode, status.read_text()


def test_no_setup_returns_command_unchanged():
    assert gate_script("", "pytest") == "pytest"
    assert gate_script("", "a || b; c") == "a || b; c"


def test_exact_script():
    assert gate_script("export A=1", "x") == (
        '{ export A=1\n} || { s=$?; printf setup > "$ORCH_GATE_STATUS"; exit "$s"; }\nx'
    )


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


def _gate_env(monkeypatch, setup):
    monkeypatch.setattr(gitops.C, "repos", {"r": {"gate_setup": setup}}, raising=False)
    monkeypatch.setattr(gitops.C, "general", {}, raising=False)
    monkeypatch.setattr(gitops.C, "gate_shell", ["bash", "-lc"], raising=False)


def _issue(cmd):
    return {"description": f"TEST: {cmd}"}


def test_run_gate_without_setup_argv_exact(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "")
    calls = []

    def fake_sh(argv, **kw):
        calls.append((argv, kw))
        return subprocess.CompletedProcess(argv, 0, "", "")

    def no_mkstemp(*a, **k):
        raise AssertionError("mkstemp called")

    monkeypatch.setattr(gitops, "sh", fake_sh)
    monkeypatch.setattr(gitops.tempfile, "mkstemp", no_mkstemp)
    assert gitops.run_gate("r", _issue("pytest"), tmp_path) == (True, "", "code")
    assert calls[0][0] == [*gitops.C.gate_shell, "pytest"]
    assert calls[0][1].get("extra_env") is None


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


def test_run_gate_timeout_removes_file(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "true")
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    def boom(argv, **kw):
        raise subprocess.TimeoutExpired(argv, 1)

    monkeypatch.setattr(gitops, "sh", boom)
    ok, why, kind = gitops.run_gate("r", _issue("true"), tmp_path)
    assert (ok, kind) == (False, "code") and "timed out" in why
    assert not list(tmp_path.glob("orch-gate-status-*"))


def test_run_gate_mkstemp_oserror_propagates(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "true")
    called = []

    def bad(*a, **k):
        raise OSError("no space")

    monkeypatch.setattr(gitops.tempfile, "mkstemp", bad)
    monkeypatch.setattr(gitops, "sh", lambda *a, **k: called.append(1))
    with pytest.raises(OSError):
        gitops.run_gate("r", _issue("true"), tmp_path)
    assert not called


@pytest.mark.parametrize(
    "content,expected",
    [("SETUP", False), ("setupx", False), ("", False), ("setup", True), ("setup\n", True)],
)
def test_setup_failed_content(tmp_path, content, expected):
    f = tmp_path / "s"
    f.write_text(content)
    assert gitops._setup_failed(str(f)) is expected


def test_setup_failed_missing_and_directory(tmp_path):
    assert gitops._setup_failed(str(tmp_path / "nope")) is False
    assert gitops._setup_failed(str(tmp_path)) is False


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX only")
def test_setup_failed_fifo_does_not_block(tmp_path):
    fifo = tmp_path / "f"
    os.mkfifo(fifo)
    import time

    t = time.monotonic()
    assert gitops._setup_failed(str(fifo)) is False
    assert time.monotonic() - t < 5


def test_remove_status_directory_logs(tmp_path, capsys):
    d = tmp_path / "d"
    d.mkdir()
    (d / "x").write_text("1")
    gitops._remove_status(str(d))
    assert "gate status file not removed" in capsys.readouterr().out


def test_remove_status_symlink_keeps_target(tmp_path):
    target = tmp_path / "t"
    target.write_text("keep")
    link = tmp_path / "l"
    link.symlink_to(target)
    gitops._remove_status(str(link))
    assert not link.exists() and not link.is_symlink()
    assert target.read_text() == "keep"


def test_test_cmd_merge_prefers_test_command(monkeypatch):
    from beads_orch import gitops

    monkeypatch.setattr(gitops.C, "repos", {"r": {"test_command": "full"}}, raising=False)
    i = {"description": "x\nTEST: narrow"}
    assert gitops.test_cmd(i, "r", merge=True) == "full"
    assert gitops.test_cmd(i, "r") == "narrow"
    assert gitops.test_cmd({"description": "x"}, "r") == "full"


def test_test_cmd_merge_falls_back_to_test_line(monkeypatch):
    from beads_orch import gitops

    monkeypatch.setattr(gitops.C, "repos", {"r": {"test_command": ""}}, raising=False)
    assert gitops.test_cmd({"description": "TEST: `narrow`"}, "r", merge=True) == "narrow"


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


def test_run_gate_default_shell_is_bash_lc(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "export A=1")
    seen = []

    def spy(argv, **kw):
        seen.append((argv, kw))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(gitops, "sh", spy)
    gitops.run_gate("r", _issue("pytest"), tmp_path)
    assert seen[0][0] == ["bash", "-lc", gate_script("export A=1", "pytest")]


def test_run_gate_passes_shell_to_classify_gate(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "")
    monkeypatch.setattr(gitops.C, "gate_shell", ["mysh", "-c"], raising=False)
    monkeypatch.setattr(
        gitops, "sh", lambda argv, **kw: subprocess.CompletedProcess(argv, 3, "out", "err")
    )
    rec = []

    def classify(rc, output, **kw):
        rec.append((rc, output, kw))
        return "code"

    monkeypatch.setattr(gitops, "classify_gate", classify)
    ok, _, kind = gitops.run_gate("r", _issue("x"), tmp_path)
    assert (ok, kind) == (False, "code")
    assert rec == [(3, "outerr", {"shell": "mysh", "setup_failed": False})]


def test_no_orch_variable_is_inherited():
    # The autouse scrub in conftest keeps outer orch variables out of every test.
    leaked = [k for k in os.environ if k.startswith("ORCH_") and not k.startswith("ORCH_TEST_")]
    assert leaked == []


def _tc(monkeypatch, repo):
    from beads_orch import gitops

    monkeypatch.setattr(gitops.C, "repos", {"r": repo}, raising=False)
    return gitops


def test_attempt_test_command_precedence(monkeypatch):
    repo = {"attempt_test_command": 'pytest -m "not e2e"', "test_command": "pytest"}
    g = _tc(monkeypatch, repo)
    assert g.test_cmd({"description": "x\nTEST: pytest tests/test_a.py"}, "r") == (
        "pytest tests/test_a.py"
    )
    assert g.test_cmd({"description": "x"}, "r") == 'pytest -m "not e2e"'
    assert g.test_cmd({"description": "x"}, "r", merge=True) == "pytest"


def test_attempt_test_command_fallbacks(monkeypatch):
    i = {"description": "x"}
    g = _tc(monkeypatch, {"attempt_test_command": "", "test_command": "pytest"})
    assert g.test_cmd(i, "r") == "pytest"
    g = _tc(monkeypatch, {"test_command": "pytest"})
    assert g.test_cmd(i, "r") == "pytest"
    g = _tc(monkeypatch, {"attempt_test_command": "quick"})
    assert g.test_cmd(i, "r") == "quick"
    g = _tc(monkeypatch, {})
    assert g.test_cmd(i, "r") == ""


def test_attempt_test_command_never_narrows_merge(monkeypatch):
    g = _tc(monkeypatch, {"attempt_test_command": "quick", "test_command": ""})
    assert g.test_cmd({"description": "x"}, "r", merge=True) == ""
