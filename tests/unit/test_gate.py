from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.adapters.gate import gate_script
from beads_orch.adapters.git import ops as git_ops
from beads_orch.app import gate as gates
from beads_orch.services import gate as gate_policy
from beads_orch.services.gate import gate_test_ids


def _marks(name):
    guard = '[ -z "${ORCH_GATE_PHASES:-}" ] || printf '
    begin = f"{guard}'begin {name}\\n' >> \"$ORCH_GATE_PHASES\"\n"
    end = (
        f'}} && s=0 || s=$?\n{guard}\'end {name} %s\\n\' "$s" >> "$ORCH_GATE_PHASES"\n'
        f'[ "$s" = 0 ] || {{ printf {name} > "$ORCH_GATE_STATUS"; exit "$s"; }}\n'
    )
    return begin, end


_BEGIN_SETUP, _END_SETUP = _marks("setup")
_BEGIN_CHECK, _END_CHECK = _marks("check")


def test_req533_no_setup_no_check():
    assert gate_script("", "cmd", "") == "cmd"


def test_no_setup_returns_command_unchanged():
    assert gate_script("", "pytest") == "pytest"
    assert gate_script("", "a || b; c") == "a || b; c"


def test_exact_script():
    assert gate_script("export A=1", "x") == (f"{_BEGIN_SETUP}{{ export A=1\n{_END_SETUP}x")


# --- run_gate / status file ---

import tempfile  # noqa: E402

from beads_orch.app import gitops  # noqa: E402
from beads_orch.platform import util  # noqa: E402


def _gate_env(monkeypatch, setup):
    monkeypatch.setattr(gitops.C, "repos", {"r": {"gate_setup": setup}}, raising=False)
    monkeypatch.setattr(gitops.C, "general", {}, raising=False)
    monkeypatch.setattr(gitops.C, "gate_shell", ["bash", "-lc"], raising=False)
    # No loaded temp_root: per-run dirs go to tempfile.gettempdir() (ADR-0042).
    monkeypatch.setattr(gitops.C, "tmp_root", None, raising=False)


def _issue(cmd):
    return {"metadata": {"test": cmd}}


def test_run_gate_without_setup_argv_exact(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "")
    calls = []

    def fake_sh(argv, **kw):
        calls.append((argv, kw))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(util, "sh", fake_sh)
    assert gates.run_gate("r", _issue("pytest"), tmp_path) == (True, "", "code")
    assert calls[0][0] == [*gitops.C.gate_shell, "pytest"]
    env = calls[0][1].get("extra_env")
    # ADR-0042: the run's own temp dir, only through the environment, removed afterwards.
    tmp = Path(env["TMPDIR"])
    # ADR-0175 Decision 5: every attempt gate gets the changed-paths file, outside tmp_path.
    changed = env.pop("ORCH_GATE_CHANGED")
    assert not changed.startswith(str(tmp_path))
    assert env == (
        {"ORCH_GATE_SCOPE": "attempt"}
        | dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(tmp))
        | {"ORCH_GATE_PHASES": str(tmp.parent / "phases")}
        | {"COLUMNS": "200", "LINES": "50"}
    )
    assert tmp.parent.parent == gate_adapter.run_root() and tmp.parent.name.startswith("gate-")
    assert not tmp.parent.exists()


def test_run_gate_timeout_removes_file(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "true")
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    seen = []

    def boom(argv, **kw):
        seen.append(Path(kw["extra_env"]["ORCH_GATE_STATUS"]))
        assert seen[0].exists()
        raise subprocess.TimeoutExpired(argv, 1)

    monkeypatch.setattr(util, "sh", boom)
    ok, why, kind = gates.run_gate("r", _issue("true"), tmp_path)
    assert (ok, kind) == (False, "code") and "timed out" in why
    # The status file lives in the run's own dir, and both are gone (ADR-0042).
    assert seen[0].parent.parent == tmp_path and seen[0].parent.name.startswith("gate-")
    assert list(tmp_path.iterdir()) == []


def test_run_gate_mkstemp_oserror_is_env_result_gate_not_started(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "true")
    called = []

    def bad(*a, **k):
        raise OSError("no space")

    monkeypatch.setattr(gitops.tempfile, "mkstemp", bad)
    monkeypatch.setattr(util, "sh", lambda *a, **k: called.append(1))
    ok, why, kind = gates.run_gate("r", _issue("true"), tmp_path)
    assert (ok, kind) == (False, "env") and why.startswith("gate data files not created")
    assert not called


@pytest.mark.parametrize(
    "content,expected",
    [("SETUP", False), ("setupx", False), ("", False), ("setup", True), ("setup\n", True)],
)
def test_setup_failed_content(tmp_path, content, expected):
    f = tmp_path / "s"
    f.write_text(content)
    assert gate_adapter.setup_failed(str(f)) is expected


def test_setup_failed_missing_and_directory(tmp_path):
    assert gate_adapter.setup_failed(str(tmp_path / "nope")) is False
    assert gate_adapter.setup_failed(str(tmp_path)) is False


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX only")
def test_setup_failed_fifo_does_not_block(tmp_path):
    fifo = tmp_path / "f"
    os.mkfifo(fifo)
    import time

    t = time.monotonic()
    assert gate_adapter.setup_failed(str(fifo)) is False
    assert time.monotonic() - t < 30  # bounds a hang only


def test_remove_status_directory_logs(tmp_path, capsys):
    d = tmp_path / "d"
    d.mkdir()
    (d / "x").write_text("1")
    gate_adapter.remove_status(str(d))
    assert "gate status file not removed" in capsys.readouterr().out


def test_remove_status_symlink_keeps_target(tmp_path):
    target = tmp_path / "t"
    target.write_text("keep")
    link = tmp_path / "l"
    link.symlink_to(target)
    gate_adapter.remove_status(str(link))
    assert not link.exists() and not link.is_symlink()
    assert target.read_text() == "keep"


def test_test_cmd_merge_prefers_test_command(monkeypatch):
    from beads_orch.app import gitops

    monkeypatch.setattr(gitops.C, "repos", {"r": {"test_command": "full"}}, raising=False)
    i = {"description": "x", "metadata": {"test": "narrow"}}
    assert gates.test_cmd(i, "r", merge=True) == "full"
    assert gates.test_cmd(i, "r") == "narrow"
    assert gates.test_cmd({"description": "x"}, "r") == "full"


def test_test_cmd_merge_falls_back_to_test_line(monkeypatch):
    from beads_orch.app import gitops

    monkeypatch.setattr(gitops.C, "repos", {"r": {"test_command": ""}}, raising=False)
    assert gates.test_cmd({"metadata": {"test": "`narrow`"}}, "r", merge=True) == "narrow"


# --- gate shell ---


def test_run_gate_default_shell_is_bash_lc(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "export A=1")
    seen = []

    def spy(argv, **kw):
        seen.append((argv, kw))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(util, "sh", spy)
    gates.run_gate("r", _issue("pytest"), tmp_path)
    assert seen[0][0] == ["bash", "-lc", gate_script("export A=1", "pytest")]


def test_run_gate_passes_shell_to_classify_gate(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "")
    monkeypatch.setattr(gitops.C, "gate_shell", ["mysh", "-c"], raising=False)
    monkeypatch.setattr(
        util, "sh", lambda argv, **kw: subprocess.CompletedProcess(argv, 3, "out", "err")
    )
    rec = []

    def classify(rc, output, **kw):
        rec.append((rc, output, kw))
        return "code"

    monkeypatch.setattr(gate_adapter, "classify_gate", classify)
    ok, _, kind = gates.run_gate("r", _issue("x"), tmp_path)
    assert (ok, kind) == (False, "code")
    assert rec == [(3, "outerr", {"shell": "mysh", "setup_failed": False})]


def test_no_orch_variable_is_inherited():
    # The autouse scrub in conftest drops outer orch variables and points ORCH_MACHINE_CONFIG
    # at a file that never exists.
    leaked = [
        k
        for k in os.environ
        if k.startswith("ORCH_") and not k.startswith("ORCH_TEST_") and k != "ORCH_MACHINE_CONFIG"
    ]
    assert leaked == []
    machine = os.environ["ORCH_MACHINE_CONFIG"]
    assert machine.endswith("no-machine.toml")
    assert not Path(machine).exists()


def _tc(monkeypatch, repo):
    from beads_orch.app import gate, gitops

    monkeypatch.setattr(gitops.C, "repos", {"r": repo}, raising=False)
    return gate


def test_attempt_test_command_precedence(monkeypatch):
    repo = {"attempt_test_command": 'pytest -m "not e2e"', "test_command": "pytest"}
    g = _tc(monkeypatch, repo)
    assert g.test_cmd(
        {"description": "x", "metadata": {"test": "pytest tests/test_a.py"}}, "r"
    ) == ("pytest tests/test_a.py")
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

from beads_orch.platform.config import C  # noqa: E402


def _git(path, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@e", *args],
        cwd=path,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def cfg(monkeypatch):
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    return C.repos["db"]


def test_fingerprint_depends_on_every_part(cfg, monkeypatch):
    base = gate_policy.fingerprint(gitops.C.gate_shell, "s", "c")
    assert base == gate_policy.fingerprint(gitops.C.gate_shell, "s", "c")
    assert base != gate_policy.fingerprint(gitops.C.gate_shell, "s2", "c")
    assert base != gate_policy.fingerprint(gitops.C.gate_shell, "s", "c2")
    assert gate_policy.fingerprint(gitops.C.gate_shell, "a", "b c") != gate_policy.fingerprint(
        gitops.C.gate_shell, "a b", "c"
    )
    monkeypatch.setattr(C, "gate_shell", ["sh", "-c"])
    assert base != gate_policy.fingerprint(gitops.C.gate_shell, "s", "c")
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"])
    first = gate_policy.fingerprint(gitops.C.gate_shell, "", "x")
    monkeypatch.setattr(C, "gate_shell", ["bash -lc"])
    assert first != gate_policy.fingerprint(gitops.C.gate_shell, "", "x")


def _issue(cmd="true"):
    return {"id": "t-1", "metadata": {"test": cmd}}


# --- rerun (ADR-0013 Decision 3) ---

import subprocess as _sp  # noqa: E402


class _R:
    def __init__(self, rc, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


def _setup_gate(monkeypatch, replies, setup="", rerun="RERUN", shell=("bash", "-lc")):
    """Patch every `sh` the gate reaches with a scripted sequence; returns the recorded calls."""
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

    for mod in (util, gate_adapter, git_ops):  # the gate shell, the tree reading, the rest
        monkeypatch.setattr(mod, "sh", fake)
    return calls


def _go(st=None):
    return gates.run_gate("r", {"id": "t-1"}, "/nowhere", st=st)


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
    from tests.linearity import assert_linear

    def run(texts):
        assert gate_test_ids(texts[0]) == []
        return gate_test_ids(texts[1])

    make = lambda n: ("FAILED " + "a" * n, "FAILED x\n" * n)  # noqa: E731
    assert assert_linear(run, make, 10**3, 10**5) == ["x"]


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
    monkeypatch.setattr(gates, "log", logged.append)
    monkeypatch.setattr(gates, "flaky_note", lambda *a, **kw: notes.append((a, kw)) or "n-1")
    return calls, logged, notes


def test_flaky_pass_logs_emits_and_notes(monkeypatch):
    from beads_orch.platform import hooks

    _, logged, notes = _flaky_gate(monkeypatch, FIRST)
    seen = []
    st = {"history": []}

    def handler(**kw):
        seen.append(kw)
        return False  # a return value never changes the verdict

    monkeypatch.setitem(hooks.HOOKS, "gate_flaky", [handler])
    monkeypatch.setattr(gate_adapter, "gate_tree", lambda path: "tree")
    assert _go(st) == (True, "", "code")
    assert [m for m in logged if "gate flaky" in m] == [f"t-1: gate flaky: {FIRST_ID} (CMD)"]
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
    from beads_orch.platform import hooks

    _, logged, notes = _flaky_gate(monkeypatch)
    seen = []
    monkeypatch.setitem(hooks.HOOKS, "gate_flaky", [lambda **kw: seen.append(kw)])
    assert _go() == (True, "", "code")
    assert [m for m in logged if "gate flaky" in m] == ["t-1: gate flaky: names not found (CMD)"]
    assert seen[0]["tests"] == []
    assert notes == [(("r", "t-1", "CMD", "x" * 2000), {"tests": []})]


def test_flaky_handler_without_kwargs_is_logged_and_verdict_kept(monkeypatch, capsys):
    from beads_orch.platform import hooks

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
    monkeypatch.setattr(gates, "emit", lambda *a, **kw: None)
    monkeypatch.setattr(gate_adapter, "gate_tree", lambda path: "tree")
    st = {}
    assert _go(st) == (True, "", "code")
    assert "gate_ok" not in st and len(notes) == 1


def test_flaky_note_failure_is_logged_and_pass_kept(monkeypatch):
    _, logged, _ = _flaky_gate(monkeypatch)
    monkeypatch.setattr(gates, "emit", lambda *a, **kw: None)

    def boom(*a, **kw):
        raise RuntimeError("bd down")

    monkeypatch.setattr(gates, "flaky_note", boom)
    assert _go() == (True, "", "code")
    assert "t-1: could not record flaky gate: bd down" in logged


def test_gate_flaky_is_a_known_event():
    from beads_orch.platform.hooks import on

    on("gate_flaky")(lambda **kw: None)


# --- attempt check (ADR-0040) ---


def test_req236_a_script_with_check():
    assert gate_script("export A=1", "x", "chk") == (
        f"{_BEGIN_SETUP}{{ export A=1\n{_END_SETUP}{_BEGIN_CHECK}{{ chk\n{_END_CHECK}x"
    )
    assert gate_script("", "x", "chk") == f"{_BEGIN_CHECK}{{ chk\n{_END_CHECK}x"
    # Key missing or empty
    assert gate_script("export A=1", "x", "") == gate_script("export A=1", "x")
    assert gate_script("", "x", "") == "x"


def _check_repo(monkeypatch, **keys):
    repo = {"test_command": "pytest", **keys}
    monkeypatch.setattr(gitops.C, "repos", {"r": repo}, raising=False)


@pytest.mark.parametrize(
    ("keys", "line", "merge", "expected"),
    [
        (
            {"attempt_check_command": "ruff check ."},
            "pytest tests/test_a.py",
            False,
            "ruff check . && pytest tests/test_a.py",
        ),
        (
            {"attempt_check_command": "ruff check .", "attempt_test_command": "pytest -m unit"},
            "",
            False,
            "ruff check . && pytest -m unit",
        ),
        ({"attempt_check_command": "ruff check ."}, "", False, "ruff check . && pytest"),
        ({"attempt_check_command": ""}, "x", False, "x"),
        ({}, "x", False, "x"),
        ({"attempt_check_command": 5}, "", False, "pytest"),
        ({"attempt_check_command": "ruff check ."}, "", True, "pytest"),
    ],
)
def test_req236_b_test_cmd_with_check(monkeypatch, keys, line, merge, expected):
    _check_repo(monkeypatch, **keys)
    issue = {"metadata": {"test": line}} if line else {"description": ""}
    assert gates.test_cmd(issue, "r", merge=merge) == expected


def test_req236_b_all_commands_empty_gives_empty(monkeypatch):
    monkeypatch.setattr(gitops.C, "repos", {"r": {"attempt_check_command": "chk"}}, raising=False)
    assert gates.test_cmd({"description": ""}, "r") == ""


def _mark_check(kw):
    open(kw["extra_env"]["ORCH_GATE_STATUS"], "w").write("check")
    return _R(1, "", "lint bad")


def test_req237_attempt_check_failure_runs_once(monkeypatch):
    calls = _setup_gate(monkeypatch, [_mark_check])
    gitops.C.repos["r"]["attempt_check_command"] = "ruff check ."
    ok, why, kind = _go()
    assert not ok and kind == "code"
    assert why.startswith("Attempt check failed (ruff check .). Reproduce with: ruff check ..\n")
    assert len([c for c in calls if c[0][0] == "bash"]) == 1


def test_req237_command_fails_after_passing_check_reruns_without_check(monkeypatch):
    calls = _setup_gate(monkeypatch, [_R(1, "bad"), _R(0)], setup="S")
    gitops.C.repos["r"]["attempt_check_command"] = "chk"
    assert _go() == (True, "", "code")
    gate_calls = [c[0] for c in calls if c[0][0] == "bash"]
    assert gate_calls == [
        ["bash", "-lc", gate_script("S", "CMD", "chk")],
        ["bash", "-lc", gate_script("S", "RERUN")],
    ]


def test_req236_tc4_attempt_check_ignores_env_ticket_and_state(monkeypatch):
    monkeypatch.setattr(gitops.C, "repos", {"r": {}}, raising=False)
    monkeypatch.setenv("attempt_check_command", "touch pwned")
    monkeypatch.setenv("ORCH_ATTEMPT_CHECK_COMMAND", "touch pwned")
    st = {"attempt_check_command": "touch pwned", "check": "touch pwned"}
    issue = {
        "id": "t-1",
        "description": 'attempt_check_command = "touch pwned"',
        "metadata": {"test": "x"},
    }
    assert gates.attempt_check("r") == ""
    assert gates.test_cmd(issue, "r") == "x"
    assert st == {"attempt_check_command": "touch pwned", "check": "touch pwned"}


def _argv_spy(monkeypatch, tmp_path):
    repo = {"gate_setup": "", "test_command": "CMD", "attempt_check_command": "CHK"}
    monkeypatch.setattr(gitops.C, "repos", {"r": repo}, raising=False)
    monkeypatch.setattr(gitops.C, "general", {"timeout_s": 7}, raising=False)
    monkeypatch.setattr(gitops.C, "gate_shell", ["bash", "-lc"], raising=False)
    calls = []

    def fake(argv, **kw):
        calls.append((argv, kw))
        return _R(0, "")

    monkeypatch.setattr(util, "sh", fake)
    return calls


def test_req236_tc6_run_command_sends_no_check(monkeypatch, tmp_path):
    calls = _argv_spy(monkeypatch, tmp_path)
    gate_adapter.run_command("r", tmp_path, "OP", 5)
    assert [c[0] for c in calls] == [["bash", "-lc", "OP"]]
    assert not (calls[0][1].get("extra_env") or {}).get("ORCH_GATE_STATUS")


def test_req236_tc6_probe_gate_sends_no_check(monkeypatch, tmp_path):
    calls = _argv_spy(monkeypatch, tmp_path)
    gate_adapter.probe_gate("r", str(tmp_path), "PROBE", 5)
    assert [c[0] for c in calls] == [["bash", "-lc", "PROBE"]]
    assert not (calls[0][1].get("extra_env") or {}).get("ORCH_GATE_STATUS")


def test_req236_tc6_release_gate_sends_no_check(monkeypatch, tmp_path):
    calls = _argv_spy(monkeypatch, tmp_path)
    gates.release_gate("r", tmp_path)
    gate = [c for c in calls if c[0][0] == "bash"]
    assert [c[0] for c in gate] == [["bash", "-lc", "CMD"]]
    assert not (gate[0][1].get("extra_env") or {}).get("ORCH_GATE_STATUS")


@pytest.mark.parametrize("repo_cfg", [{}, {"fix_command": ""}])
def test_req684_run_fix_without_key_starts_nothing(monkeypatch, repo_cfg):
    monkeypatch.setattr(gitops.C, "repos", {"r": repo_cfg}, raising=False)

    def boom(*a, **kw):
        raise AssertionError("_gate_once must not run")

    monkeypatch.setattr(gate_adapter, "stage_run", boom)
    assert gitops.run_fix("r", "/nonexistent", "t-1") is None
