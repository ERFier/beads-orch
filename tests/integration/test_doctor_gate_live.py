"""The flagged gate and live doctor checks with the fake agent (ADR-0023 D5)."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.adapters.strategies import Strategy
from beads_orch.app import doctor
from beads_orch.app.doctor import make_context
from beads_orch.core.failures import Failure
from beads_orch.platform import hooks
from beads_orch.platform.config import C
from beads_orch.platform.util import git

pytestmark = [
    pytest.mark.skipif(os.name == "nt", reason="uses POSIX shell scripts"),
    pytest.mark.component("gate"),
]


@pytest.fixture
def app(workspace):
    ws = workspace(single=True)
    C.load(ws.sys / "orch.toml")
    return ws.sys


def _gate(**keys):
    C.repos["app"].update(keys)
    return doctor.run(make_context(C), only=["gate"], deep=True)


def _live(monkeypatch, tmp_path, **env):
    log = tmp_path / "live.log"
    monkeypatch.setenv("FAKE_LIVE_LOG", str(log))
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    lines = doctor.run(make_context(C), only=["live"], live=True)
    entries = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
    return lines, entries


def _text(lines):
    return " ".join(f"{ln.label} {ln.message} {ln.hint}" for ln in lines)


def test_gate_tool_missing_in_the_gate_venv(app, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    (line,) = _gate(gate_setup=f"export PATH={empty}", test_command="pytest -q")
    assert (line.label, line.status) == ("gate:app", "fail")
    assert line.message == "pytest not found after gate_setup"
    assert line.hint == "install pytest into the environment that gate_setup activates"


def test_gate_programs_found_and_no_command(app):
    (line,) = _gate(test_command="sh -c true", gate_rerun="ls", attempt_test_command="sh x")
    assert (line.status, line.message) == ("ok", "sh, ls found")
    for k in ("test_command", "gate_rerun", "attempt_test_command", "attempt_check_command"):
        C.repos["app"].pop(k, None)
    (line,) = doctor.run(make_context(C), only=["gate"], deep=True)
    assert (line.status, line.message) == ("ok", "no gate command configured")


def test_req238_b_doctor_probes_attempt_check_command(app):
    for key in ("test_command", "integration_test_command", "attempt_test_command", "gate_rerun"):
        C.repos["app"].pop(key, None)
    (line,) = _gate(attempt_check_command="sh -c true")
    assert (line.status, line.message) == ("ok", "sh found")

    (line,) = _gate(attempt_check_command="orch-no-such-checker")
    assert line.status != "ok"
    assert "orch-no-such-checker" in line.message


def test_req686_doctor_probes_fix_command(app):
    for key in ("test_command", "integration_test_command", "attempt_test_command", "gate_rerun"):
        C.repos["app"].pop(key, None)
    (line,) = _gate(fix_command="sh -c true")
    assert (line.status, line.message) == ("ok", "sh found")

    (line,) = _gate(fix_command="orch-no-such-fixer")
    assert line.status != "ok"
    assert "orch-no-such-fixer" in line.message


def test_gate_setup_failed_and_timeout(app, monkeypatch):
    (line,) = _gate(gate_setup="(exit 3)", test_command="sh x")
    assert line.status == "fail"
    assert line.message.startswith("gate_setup failed (exit 3)")
    C.general["timeout_s"] = 1
    (line,) = _gate(gate_setup="sleep 30", test_command="sh x")
    assert (line.status, line.message) == ("fail", "gate probe timed out")


def test_req121_a_gate_runs_only_with_the_flag(app, tmp_path, monkeypatch):
    marker = tmp_path / "marker"
    state_file = app / ".orchestra" / "state.json"
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_bytes(b'{"sentinel": "unchanged"}\n')
    state_before = state_file.read_bytes()
    refs_before = {
        name: git("for-each-ref", "refs/heads", cwd=(C.root / repo["path"]).resolve()).stdout
        for name, repo in C.repos.items()
    }
    bd_log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(bd_log))
    C.repos["app"].update(gate_setup=f"touch {marker}", test_command="sh x")
    assert doctor.run(make_context(C), only=["gate"]) == []
    assert not marker.exists()
    doctor.run(make_context(C), only=["gate"], deep=True)
    assert marker.exists()
    assert state_file.read_bytes() == state_before
    refs_after = {
        name: git("for-each-ref", "refs/heads", cwd=(C.root / repo["path"]).resolve()).stdout
        for name, repo in C.repos.items()
    }
    assert refs_after == refs_before
    calls = (
        [json.loads(line)["argv"] for line in bd_log.read_text().splitlines()]
        if bd_log.exists()
        else []
    )
    assert all(call and call[0] in {"list", "show"} for call in calls)


@pytest.mark.req("REQ-186")
@pytest.mark.parametrize("mode", ["gate", "live"])
def test_req186_flagged_doctor_checks_leave_state_refs_and_bd_log_unchanged(
    app, monkeypatch, tmp_path, mode
):
    state_file = app / ".orchestra" / "state.json"
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_bytes(b'{"sentinel": "unchanged"}\n')
    state_before = state_file.read_bytes()
    refs_before = {
        name: git("for-each-ref", "refs/heads", cwd=(C.root / repo["path"]).resolve()).stdout
        for name, repo in C.repos.items()
    }
    bd_log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(bd_log))

    if mode == "gate":
        C.repos["app"].update(gate_setup="true", test_command="sh x")
        doctor.run(make_context(C), only=["gate"], deep=True)
    else:
        _live(monkeypatch, tmp_path)

    assert state_file.read_bytes() == state_before
    refs_after = {
        name: git("for-each-ref", "refs/heads", cwd=(C.root / repo["path"]).resolve()).stdout
        for name, repo in C.repos.items()
    }
    assert refs_after == refs_before
    assert not bd_log.exists() or bd_log.read_bytes() == b""


def test_req121_b_unparsable_commands_run_nothing(app, tmp_path):
    marker = tmp_path / "m"
    (line,) = _gate(test_command=f"FOO=1 $(touch {marker}) x", gate_rerun='a "b')
    assert line.status == "warn"
    assert "cannot take the first program of test_command" in line.message
    assert "cannot take the first program of gate_rerun" in line.message
    assert not marker.exists()


def test_req121_e_unparsable_attempt_check_runs_nothing(app, tmp_path):
    for key in ("test_command", "integration_test_command", "attempt_test_command", "gate_rerun"):
        C.repos["app"].pop(key, None)
    marker = tmp_path / "m"
    (line,) = _gate(attempt_check_command=f"FOO=1 $(touch {marker}) x")
    assert line.status == "warn"
    assert "cannot take the first program of attempt_check_command" in line.message
    assert not marker.exists()


def test_req121_c_gate_cwd_is_a_removed_checkout(app, tmp_path):
    out = tmp_path / "pwd"
    before = git("status", "--porcelain", cwd=app).stdout
    _gate(gate_setup=f"pwd > {out}", test_command="sh x")
    cwd = Path(out.read_text().strip())
    assert cwd.resolve() != app.resolve()
    assert not cwd.exists()
    assert git("status", "--porcelain", cwd=app).stdout == before


def test_req121_d_gate_output_is_never_shown(app):
    lines = _gate(gate_setup="echo SECRET-MARK; echo SECRET-MARK >&2", test_command="sh x")
    assert "SECRET-MARK" not in _text(lines)


def test_live_off_by_default_and_one_run_per_tool(app, monkeypatch, tmp_path):
    log = tmp_path / "live.log"
    monkeypatch.setenv("FAKE_LIVE_LOG", str(log))
    assert doctor.run(make_context(C), only=["live"]) == []
    assert not log.exists()
    lines, entries = _live(monkeypatch, tmp_path)
    assert {ln.label for ln in lines} == {f"live:{t}" for t in make_context(C).tools}
    assert all((ln.status, ln.message) == ("ok", "answered") for ln in lines)
    assert len(entries) == len(lines)


def test_req122_a_b_prompt_env_and_sessions(app, monkeypatch, tmp_path):
    for tool in C.tools.values():
        tool["agent"] = "claude-code"
    _lines, entries = _live(monkeypatch, tmp_path)
    assert {e["prompt"] for e in entries} == {"Reply with OK."}
    assert {e["ticket"] for e in entries} == {None}
    assert len({e["session"] for e in entries}) == len(entries) > 1


def test_req122_c_live_cwd_is_a_removed_temp_dir(app, monkeypatch, tmp_path):
    _lines, entries = _live(monkeypatch, tmp_path)
    for e in entries:
        cwd = Path(e["cwd"])
        assert cwd.name.startswith("orch-doctor-live-")
        assert cwd.parent.resolve() == Path(tempfile.gettempdir()).resolve()
        assert not cwd.exists()


def test_req122_d_output_is_never_shown(app, monkeypatch, tmp_path):
    lines, _ = _live(monkeypatch, tmp_path, FAKE_LIVE_OUT="OK \x1b]0;pwned\x07 SECRET-MARK")
    assert lines and all(ln.message == "answered" for ln in lines)
    assert "SECRET-MARK" not in _text(lines) and "\x1b" not in _text(lines)


def test_live_no_ok_and_failed_exit(app, monkeypatch, tmp_path):
    lines, _ = _live(monkeypatch, tmp_path, FAKE_LIVE_OUT="nope")
    assert {(ln.status, ln.message) for ln in lines} == {("warn", "ran but did not answer OK")}
    lines, _ = _live(monkeypatch, tmp_path, FAKE_LIVE_EXIT="1")
    assert {(ln.status, ln.message) for ln in lines} == {("fail", "no answer (exit 1)")}


class _Quota(Strategy):
    name = "doctor-quota"

    def classify(self, stdout, stderr):
        return Failure(self.mode, "detail SECRET-MARK")

    mode = "quota"


class _Evil(_Quota):
    name = "doctor-evil"
    mode = "\x1b[2Jevil"


class _Raises(Strategy):
    name = "doctor-raises"

    def classify(self, stdout, stderr):
        raise RuntimeError("SECRET-MARK")


@pytest.mark.parametrize(
    ("cls", "message"),
    [
        (_Quota, "no answer (exit 1, quota)"),
        (_Evil, "no answer (exit 1)"),
        (_Raises, "no answer (exit 1)"),
    ],
)
def test_req122_d_class_word_only_quota_or_network(app, monkeypatch, tmp_path, cls, message):
    monkeypatch.setitem(hooks.STRATEGIES, cls.name, cls())
    for tool in C.tools.values():
        tool["agent"] = cls.name
    lines, _ = _live(monkeypatch, tmp_path, FAKE_LIVE_EXIT="1")
    assert {ln.message for ln in lines} == {message}
    assert "SECRET-MARK" not in _text(lines)


def test_live_warn_gets_the_class_word(app, monkeypatch, tmp_path):
    monkeypatch.setitem(hooks.STRATEGIES, _Quota.name, _Quota())
    for tool in C.tools.values():
        tool["agent"] = _Quota.name
    lines, _ = _live(monkeypatch, tmp_path, FAKE_LIVE_OUT="nope")
    assert {ln.message for ln in lines} == {"ran but did not answer OK (quota)"}


def test_live_timeout_uses_the_constant(app, monkeypatch, tmp_path):
    monkeypatch.setattr(doctor, "LIVE_TIMEOUT", 1)
    lines, _ = _live(monkeypatch, tmp_path, FAKE_LIVE_SLEEP="5")
    assert {(ln.status, ln.message) for ln in lines} == {("fail", "no answer in 1 s")}


def test_live_tool_that_cannot_start(app, monkeypatch, tmp_path):
    for tool in C.tools.values():
        tool["cmd"] = [str(tmp_path / "missing-agent"), "{prompt}"]
    lines, _ = _live(monkeypatch, tmp_path)
    assert {ln.status for ln in lines} == {"fail"}


def test_req122_e_no_state_or_journal_written(app, monkeypatch, tmp_path):
    before = sorted(p.name for p in C.data.glob("*")) if C.data.exists() else []
    _live(monkeypatch, tmp_path)
    after = sorted(p.name for p in C.data.glob("*")) if C.data.exists() else []
    assert after == before
    assert not (C.data / "runs.jsonl").exists() and not (C.data / "state.json").exists()


def _cli(app, monkeypatch, tmp_path, *args):
    import subprocess
    import sys

    log = tmp_path / "cli-live.log"
    monkeypatch.setenv("FAKE_LIVE_LOG", str(log))
    monkeypatch.setenv("ORCH_AGENT_CONFIG", str(app / "orch.toml"))
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "doctor", *args],
        cwd=app,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return r, log


@pytest.mark.parametrize("flag", ["--gate", "--live"])
def test_doctor_flags_are_refused_inside_an_agent_run(app, monkeypatch, tmp_path, flag):
    r, log = _cli(app, monkeypatch, tmp_path, flag)
    assert r.returncode == 2
    assert "orch doctor: dispatcher commands are not available inside an agent run" in r.stderr
    assert r.stdout == "" and not log.exists()


def test_plain_doctor_runs_inside_an_agent_run(app, monkeypatch, tmp_path):
    r, log = _cli(app, monkeypatch, tmp_path)
    assert "doctor: " in r.stdout.splitlines()[-1]
    assert "not available" not in r.stderr and not log.exists()


def _ticket_with_test_line(ws_app, marker):
    """A ticket in the fake bd of `app` whose metadata `test` carries a gate command."""
    import subprocess

    env = os.environ | {"BEADS_DIR": str(ws_app / ".beads")}
    subprocess.run(
        ["bd", "create", "--title", f"TEST: touch {marker}", "--metadata",
         json.dumps({"test": f"touch {marker}"}), "--json"],
        cwd=ws_app, env=env, capture_output=True, text=True, check=True,
    )  # fmt: skip


def test_req121_b_ticket_test_line_is_never_run(app, tmp_path):
    marker = tmp_path / "ticket-marker"
    _ticket_with_test_line(app, marker)
    (line,) = _gate(test_command="pytest -q")
    assert line.status in ("ok", "fail")
    assert not marker.exists()


def test_req121_b_only_the_three_configured_fields_are_read(app, tmp_path):
    marker = tmp_path / "other"
    (line,) = _gate(
        test_command="sh x", other_command=f"touch {marker}", gate_script=f"touch {marker}"
    )
    assert line.message == "sh found"
    assert not marker.exists()


def test_req121_b_program_with_shell_metacharacters_gets_a_warning(app, tmp_path):
    marker = tmp_path / "m"
    for cmd in (f"$(touch {marker})", f"`touch {marker}`", f"'a;touch {marker}' x", "$HOME/x y"):
        (line,) = _gate(test_command=cmd)
        assert line.status == "warn", cmd
        assert not marker.exists(), cmd


def test_gate_duplicate_first_programs_are_probed_once(app, tmp_path):
    count = tmp_path / "count"
    C.repos["app"].update(gate_setup=f"echo x >> {count}")
    (line,) = _gate(test_command="sh -c a", attempt_test_command="sh -c b", gate_rerun="sh c")
    assert line.message == "sh found"
    assert count.read_text().count("x") == 1


def test_gate_flag_free_run_skips_a_repo_without_commands(app):
    for k in ("test_command", "gate_rerun", "attempt_test_command", "attempt_check_command"):
        C.repos["app"].pop(k, None)
    (line,) = doctor.run(make_context(C), only=["gate"], deep=True)
    assert line.message == "no gate command configured"


def test_req121_d_timeout_is_capped_at_600(app, monkeypatch):
    seen = []

    def probe(db, cwd, cmd, timeout, output=None):
        seen.append(timeout)
        return 0, False

    monkeypatch.setattr(gate_adapter, "probe_gate", probe)
    C.general["timeout_s"] = 99999
    _gate(test_command="sh x")
    C.general["timeout_s"] = 30
    _gate(test_command="sh x")
    assert seen == [600, 30]


def test_req122_c_timed_out_run_leaves_no_child(app, monkeypatch, tmp_path):
    pidf = tmp_path / "child.pid"
    script = tmp_path / "slow-agent"
    script.write_text(
        f"#!/bin/sh\nsleep 60 &\necho $! > {pidf}\nsleep 60\n"
    )  # fmt: skip
    script.chmod(0o755)
    for tool in C.tools.values():
        tool["cmd"] = [str(script), "{prompt}"]
    monkeypatch.setattr(doctor, "LIVE_TIMEOUT", 1)
    lines = doctor.run(make_context(C), only=["live"], live=True)
    assert {(ln.status, ln.message) for ln in lines} == {("fail", "no answer in 1 s")}
    pid = int(pidf.read_text().split()[-1])
    import time

    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        os.kill(pid, 9)
        pytest.fail("the child of the timed-out live run is still running")


def test_req122_a_one_prompt_per_tool_even_when_roles_share_it(app, monkeypatch, tmp_path):
    from beads_orch.platform.config import role_tools

    refs = [t for rc in C.roles.values() for t in role_tools(rc)]
    ctx = make_context(C)
    assert len(refs) > len(ctx.tools)  # at least one tool is referenced by two roles
    _lines, entries = _live(monkeypatch, tmp_path)
    assert len(entries) == len(ctx.tools)


def test_req122_d_ok_needs_the_word_within_the_first_64_kib(app, monkeypatch, tmp_path):
    lines, _ = _live(monkeypatch, tmp_path, FAKE_LIVE_OUT="x" * 70000 + " OK")
    assert {ln.status for ln in lines} == {"warn"}
    lines, _ = _live(monkeypatch, tmp_path, FAKE_LIVE_OUT="OKAY")
    assert {ln.status for ln in lines} == {"warn"}


def test_req122_e_existing_state_and_journal_are_unchanged(app, monkeypatch, tmp_path):
    import hashlib

    C.data.mkdir(parents=True, exist_ok=True)
    files = {"state.json": b'{"x": 1}', "runs.jsonl": b'{"v": 1}\n'}
    for name, data in files.items():
        (C.data / name).write_bytes(data)

    def digest():
        return {
            str(p): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(C.data.rglob("*"))
            if p.is_file()
        }

    before = digest()
    _live(monkeypatch, tmp_path)
    _gate(test_command="sh x")
    assert digest() == before


def test_req122_b_the_prompt_is_the_constant_and_has_no_env_values(app, monkeypatch, tmp_path):
    monkeypatch.setenv("ORCH_TICKET", "should-not-leak")
    monkeypatch.setenv("SECRET_ENV", "SECRET-MARK")
    _lines, entries = _live(monkeypatch, tmp_path)
    assert {e["prompt"] for e in entries} == {doctor.LIVE_PROMPT}
    assert doctor.LIVE_PROMPT == "Reply with OK."


@pytest.mark.parametrize("flags", [["--gate", "--live"], ["--live", "--gate"]])
def test_refusal_applies_to_both_flags_together(app, monkeypatch, tmp_path, flags):
    r, log = _cli(app, monkeypatch, tmp_path, *flags)
    assert r.returncode == 2
    assert "not available inside an agent run" in r.stderr
    assert r.stdout == "" and not log.exists()


def test_plain_doctor_inside_an_agent_run_writes_nothing(app, monkeypatch, tmp_path):
    import hashlib

    def digest():
        return {
            str(p): hashlib.sha256(p.read_bytes()).hexdigest()
            for base in (app / ".orchestra", app / ".beads", app / ".git")
            for p in base.rglob("*")
            if p.is_file()
        }

    before = digest()
    r, log = _cli(app, monkeypatch, tmp_path)
    assert "Traceback" not in r.stderr
    assert digest() == before and not log.exists()


def test_req686_unparsable_fix_command_runs_nothing(app, tmp_path):
    for key in ("test_command", "integration_test_command", "attempt_test_command", "gate_rerun"):
        C.repos["app"].pop(key, None)
    marker = tmp_path / "m"
    (line,) = _gate(fix_command=f"FOO=1 $(touch {marker}) x")
    assert line.status == "warn"
    assert "cannot take the first program of fix_command" in line.message
    assert not marker.exists()
