from __future__ import annotations

import os
import subprocess

import pytest

from beads_orch.gitops import gate_script, gate_test_ids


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


# ---- gate reuse (ADR-0013 Decisions 2 and 6)

from beads_orch.config import C  # noqa: E402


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


def test_fingerprint_depends_on_every_part(cfg, monkeypatch):
    base = gitops.gate_fingerprint("s", "c")
    assert base == gitops.gate_fingerprint("s", "c")
    assert base != gitops.gate_fingerprint("s2", "c")
    assert base != gitops.gate_fingerprint("s", "c2")
    assert gitops.gate_fingerprint("a", "b c") != gitops.gate_fingerprint("a b", "c")
    monkeypatch.setattr(C, "gate_shell", ["sh", "-c"])
    assert base != gitops.gate_fingerprint("s", "c")
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"])
    first = gitops.gate_fingerprint("", "x")
    monkeypatch.setattr(C, "gate_shell", ["bash -lc"])
    assert first != gitops.gate_fingerprint("", "x")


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


def _issue(cmd="true"):
    return {"id": "t-1", "description": f"TEST: {cmd}"}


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

import subprocess as _sp  # noqa: E402


class _R:
    def __init__(self, rc, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


def _setup_gate(monkeypatch, replies, setup="", rerun="RERUN", shell=("bash", "-lc")):
    """Patch gitops.sh with a scripted sequence; returns the recorded calls."""
    calls = []
    it = iter(replies)
    repo = {"gate_setup": setup, "gate_rerun": rerun, "test_command": "CMD"}
    monkeypatch.setattr(gitops.C, "repos", {"r": repo}, raising=False)
    monkeypatch.setattr(gitops.C, "general", {"timeout_s": 7}, raising=False)
    monkeypatch.setattr(gitops.C, "gate_shell", list(shell), raising=False)

    def fake(argv, **kw):
        calls.append((argv, kw))
        if argv[0] == "git":
            return _R(0, "abc\n")
        r = next(it)
        if isinstance(r, BaseException):
            raise r
        if callable(r):
            r = r(kw)
        return r

    monkeypatch.setattr(gitops, "sh", fake)
    return calls


def _go(st=None):
    return gitops.run_gate("r", {"id": "t-1"}, "/nowhere", st=st)


def _mark_setup(kw):
    open(kw["extra_env"]["ORCH_GATE_STATUS"], "w").write("setup")
    return _R(1, "", "boom")


def test_no_gate_rerun_runs_once(monkeypatch):
    calls = _setup_gate(monkeypatch, [_R(1, "bad")], rerun="")
    assert _go() == (
        False,
        "Acceptance gate failed (CMD). Reproduce with: CMD.\nbad",
        "code",
    )
    assert len(calls) == 1


def test_rerun_passes(monkeypatch):
    calls = _setup_gate(monkeypatch, [_R(1, "bad"), _R(0)])
    st = {}
    assert _go(st) == (True, "", "code")
    assert "gate_ok" not in st
    gate_calls = [c for c in calls if c[0][0] == "bash"]
    assert [c[0] for c in gate_calls] == [["bash", "-lc", "CMD"], ["bash", "-lc", "RERUN"]]
    assert gate_calls[1][1]["timeout"] == 7 and gate_calls[1][1]["group"] is True


@pytest.mark.parametrize(
    "first",
    [_R(127, "", "bash: foo: command not found"), _R(1, "", "bash: foo: command not found")],
)
def test_env_failure_is_not_rerun(monkeypatch, first):
    calls = _setup_gate(monkeypatch, [first])
    ok, _, kind = _go()
    assert not ok and kind == "env" and len(calls) == 1


def test_setup_failure_is_not_rerun(monkeypatch):
    calls = _setup_gate(monkeypatch, [_mark_setup], setup="S")
    ok, why, kind = _go()
    assert (ok, kind) == (False, "env") and why.startswith("gate setup failed (exit 1)")
    assert len(calls) == 1


def test_timeout_is_not_rerun(monkeypatch):
    calls = _setup_gate(monkeypatch, [_sp.TimeoutExpired("x", 1)])
    assert _go() == (False, "Acceptance gate timed out (CMD) after 7 s; last output:\n", "code")
    assert len(calls) == 1


def test_timeout_keeps_output_tail(monkeypatch):
    exc = _sp.TimeoutExpired("x", 1, output="start" + "x" * 3000 + "END")
    exc.stderr = "err"
    calls = _setup_gate(monkeypatch, [exc])
    ok, why, kind = _go()
    head = "Acceptance gate timed out (CMD) after 7 s; last output:\n"
    assert (ok, kind) == (False, "code")
    assert why.startswith(head) and why.endswith("END" + "err")
    assert len(why) - len(head) == 2500 and "start" not in why
    assert len(calls) == 1


def test_timeout_bytes_output_is_decoded(monkeypatch):
    exc = _sp.TimeoutExpired("x", 1, output=b"out\xff")
    _setup_gate(monkeypatch, [exc])
    assert _go()[1].endswith("out�")


def test_timeout_without_output(monkeypatch):
    exc = _sp.TimeoutExpired("x", 1)
    exc.stdout = exc.stderr = None
    _setup_gate(monkeypatch, [exc])
    assert _go()[1].endswith("last output:\n")


def test_timeout_real_process_keeps_output(monkeypatch):
    import time

    monkeypatch.setattr(gitops.C, "repos", {"r": {}}, raising=False)
    monkeypatch.setattr(gitops.C, "general", {"timeout_s": 1}, raising=False)
    monkeypatch.setattr(gitops.C, "gate_shell", ["bash", "-c"], raising=False)
    t0 = time.monotonic()
    ok, why, kind = gitops._execute_gate("r", "echo MARK; sleep 30", ".")[:3]
    assert time.monotonic() - t0 < 10
    assert (ok, kind) == (False, "code") and "MARK" in why and "after 1 s" in why


def test_rerun_exit_5_is_failure(monkeypatch):
    _setup_gate(monkeypatch, [_R(1, "a"), _R(5, "no tests")])
    ok, why, kind = _go()
    assert (ok, kind) == (False, "code")
    assert why == (
        "Acceptance gate failed (CMD). Reproduce with: CMD.\na\nRerun failed (RERUN):\nno tests"
    )


def test_rerun_setup_failure_is_env(monkeypatch):
    _setup_gate(monkeypatch, [_R(1, "a"), _mark_setup], setup="S")
    ok, why, kind = _go()
    assert (ok, kind) == (False, "env") and why.startswith("gate setup failed (exit 1)")


def test_rerun_env_failure_message(monkeypatch):
    _setup_gate(monkeypatch, [_R(1, "a"), _R(127, "", "bash: foo: command not found")])
    ok, why, kind = _go()
    assert (ok, kind) == (False, "env")
    assert why.startswith("Acceptance gate failed (RERUN). Reproduce with: RERUN.\n")


def test_rerun_timeout(monkeypatch):
    _setup_gate(monkeypatch, [_R(1, "a"), _sp.TimeoutExpired("x", 1)])
    ok, why, kind = _go()
    assert (ok, kind) == (False, "code")
    assert why == "Acceptance gate failed (CMD). Reproduce with: CMD.\na\nRerun timed out (RERUN)"


def test_finding_names_failing_tests_before_tail(monkeypatch):
    out = "FAILED tests/test_a.py::test_x - AssertionError\nERROR tests/test_b.py::test_y"
    _setup_gate(monkeypatch, [_R(1, out)], rerun="")
    _, why, _ = _go()
    assert why == (
        "Acceptance gate failed (CMD). Failing tests: tests/test_a.py::test_x, "
        f"tests/test_b.py::test_y. Reproduce with: CMD.\n{out}"
    )


def test_first_run_ids_come_from_whole_output(monkeypatch):
    out1 = "FAILED a::t\n" + "x" * 3000
    _setup_gate(monkeypatch, [_R(1, out1), _R(1, "y")])
    _, why, _ = _go()
    assert why.startswith("Acceptance gate failed (CMD). Failing tests: a::t. Reproduce")
    assert "Rerun failed (RERUN):\ny" in why


def test_finding_without_ids_has_no_failing_tests(monkeypatch):
    _setup_gate(monkeypatch, [_R(1, "plain output")], rerun="")
    _, why, _ = _go()
    assert "Failing tests:" not in why
    assert why == "Acceptance gate failed (CMD). Reproduce with: CMD.\nplain output"


def test_ids_from_pytest_summary_lines():
    out = "FAILED tests/test_a.py::test_x - AssertionError\nERROR tests/test_b.py::test_y"
    assert gate_test_ids(out) == ["tests/test_a.py::test_x", "tests/test_b.py::test_y"]


@pytest.mark.parametrize(
    "tid", ["$(touch", "a;b", "x\x1b[2J", "a=b", "--help", "-x", "tést", "a" * 201]
)
def test_unsafe_ids_are_dropped(tid):
    assert gate_test_ids(f"FAILED {tid}") == []


def test_safe_ids_are_kept():
    assert gate_test_ids("FAILED t[1-2]\nFAILED a/b.py::C::t") == ["t[1-2]", "a/b.py::C::t"]
    assert gate_test_ids("FAILED " + "a" * 200) == ["a" * 200]


def test_ids_capped_deduplicated_and_line_anchored():
    many = "\n".join(f"FAILED t{i}" for i in range(15))
    assert gate_test_ids(many) == [f"t{i}" for i in range(10)]
    assert gate_test_ids("FAILED x\nERROR x\nFAILED x") == ["x"]
    assert gate_test_ids("  FAILED x") == []
    assert gate_test_ids("no pytest here") == []


def test_ids_scan_is_linear():
    import time

    t0 = time.monotonic()
    assert gate_test_ids("FAILED " + "a" * 10**6) == []
    assert gate_test_ids("FAILED x\n" * 10**6) == ["x"]
    assert time.monotonic() - t0 < 2


def test_tails_are_capped(monkeypatch):
    out1 = "S1" + "x" * 9996 + "E1"
    out2 = "S2" + "y" * 9996 + "E2"
    _setup_gate(monkeypatch, [_R(1, out1), _R(1, out2)])
    _, why, _ = _go()
    assert "E1" in why and "E2" in why and "S1" not in why and "S2" not in why
    assert len(why) < 2600


def test_rerun_argv_ignores_first_output(monkeypatch):
    calls = _setup_gate(monkeypatch, [_R(1, "--deselect z $(touch pwned)"), _R(0)], setup="S")
    assert _go() == (True, "", "code")
    assert calls[1][0] == ["bash", "-lc", gate_script("S", "RERUN")]
    assert (
        calls[0][1]["extra_env"]["ORCH_GATE_STATUS"] != calls[1][1]["extra_env"]["ORCH_GATE_STATUS"]
    )


# --- flaky recording (ADR-0013 Decision 4, REQ-51) ---


FIRST = "FAILED tests/test_strategies.py::test_claude_code_req66_fast"
FIRST_ID = "tests/test_strategies.py::test_claude_code_req66_fast"


def _flaky_gate(monkeypatch, first="x" * 2000):
    calls = _setup_gate(monkeypatch, [_R(1, first), _R(0)])
    logged, notes = [], []
    monkeypatch.setattr(gitops, "log", logged.append)
    monkeypatch.setattr(gitops, "flaky_note", lambda *a, **kw: notes.append((a, kw)) or "n-1")
    return calls, logged, notes


def test_flaky_pass_logs_emits_and_notes(monkeypatch):
    from beads_orch import hooks

    _, logged, notes = _flaky_gate(monkeypatch, FIRST)
    seen = []
    st = {"history": []}

    def handler(**kw):
        seen.append(kw)
        return False  # a return value never changes the verdict

    monkeypatch.setitem(hooks.HOOKS, "gate_flaky", [handler])
    monkeypatch.setattr(gitops, "gate_tree", lambda path: "tree")
    assert _go(st) == (True, "", "code")
    assert logged == [f"t-1: gate flaky: {FIRST_ID} (CMD)"]
    assert seen == [
        {
            "db": "r",
            "ticket": {"id": "t-1"},
            "command": "CMD",
            "output": FIRST,
            "tests": [FIRST_ID],
        }
    ]
    assert notes == [(("r", "t-1", "CMD", FIRST), {"tests": [FIRST_ID]})]
    assert st["history"] == [f"Gate flaky: {FIRST_ID} (CMD)"]


def test_flaky_pass_without_names(monkeypatch):
    from beads_orch import hooks

    _, logged, notes = _flaky_gate(monkeypatch)
    seen = []
    monkeypatch.setitem(hooks.HOOKS, "gate_flaky", [lambda **kw: seen.append(kw)])
    assert _go() == (True, "", "code")
    assert logged == ["t-1: gate flaky: names not found (CMD)"]
    assert seen[0]["tests"] == []
    assert notes == [(("r", "t-1", "CMD", "x" * 2000), {"tests": []})]


def test_flaky_handler_without_kwargs_is_logged_and_verdict_kept(monkeypatch, capsys):
    from beads_orch import hooks

    _, _, notes = _flaky_gate(monkeypatch, FIRST)

    def handler(db, ticket, command, output):
        raise AssertionError("unreachable")

    monkeypatch.setitem(hooks.HOOKS, "gate_flaky", [handler])
    assert _go() == (True, "", "code")
    out = capsys.readouterr().out
    assert "hook handler for gate_flaky failed" in out and "TypeError" in out
    assert len(notes) == 1


def test_flaky_pass_with_st_does_not_record_gate_ok(monkeypatch):
    _, _, notes = _flaky_gate(monkeypatch)
    monkeypatch.setattr(gitops, "emit", lambda *a, **kw: None)
    monkeypatch.setattr(gitops, "gate_tree", lambda path: "tree")
    st = {}
    assert _go(st) == (True, "", "code")
    assert "gate_ok" not in st and len(notes) == 1


def test_flaky_note_failure_is_logged_and_pass_kept(monkeypatch):
    _, logged, _ = _flaky_gate(monkeypatch)
    monkeypatch.setattr(gitops, "emit", lambda *a, **kw: None)

    def boom(*a, **kw):
        raise RuntimeError("bd down")

    monkeypatch.setattr(gitops, "flaky_note", boom)
    assert _go() == (True, "", "code")
    assert "t-1: could not record flaky gate: bd down" in logged


def test_gate_flaky_is_a_known_event():
    from beads_orch.hooks import on

    on("gate_flaky")(lambda **kw: None)
