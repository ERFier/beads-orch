"""The flagged gate and live doctor checks with the fake agent (ADR-0023 D5)."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import pytest

from beads_orch import doctor, hooks
from beads_orch.config import C
from beads_orch.doctor import make_context
from beads_orch.strategies import Failure, Strategy
from beads_orch.util import git

pytestmark = pytest.mark.skipif(os.name == "nt", reason="uses POSIX shell scripts")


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
    for k in ("test_command", "gate_rerun", "attempt_test_command"):
        C.repos["app"].pop(k, None)
    (line,) = doctor.run(make_context(C), only=["gate"], deep=True)
    assert (line.status, line.message) == ("ok", "no gate command configured")


def test_gate_setup_failed_and_timeout(app, monkeypatch):
    (line,) = _gate(gate_setup="(exit 3)", test_command="sh x")
    assert (line.status, line.message) == ("fail", "gate_setup failed (exit 3)")
    C.general["timeout_s"] = 1
    (line,) = _gate(gate_setup="sleep 30", test_command="sh x")
    assert (line.status, line.message) == ("fail", "gate probe timed out")


def test_req121_a_gate_runs_only_with_the_flag(app, tmp_path):
    marker = tmp_path / "marker"
    C.repos["app"].update(gate_setup=f"touch {marker}", test_command="sh x")
    assert doctor.run(make_context(C), only=["gate"]) == []
    assert not marker.exists()
    doctor.run(make_context(C), only=["gate"], deep=True)
    assert marker.exists()


def test_req121_b_unparsable_commands_run_nothing(app, tmp_path):
    marker = tmp_path / "m"
    (line,) = _gate(test_command=f"FOO=1 $(touch {marker}) x", gate_rerun='a "b')
    assert line.status == "warn"
    assert "cannot take the first program of test_command" in line.message
    assert "cannot take the first program of gate_rerun" in line.message
    assert not marker.exists()


def test_req121_c_gate_cwd_is_a_removed_temp_dir(app, tmp_path):
    out = tmp_path / "pwd"
    before = git("status", "--porcelain", cwd=app).stdout
    _gate(gate_setup=f"pwd > {out}", test_command="sh x")
    cwd = Path(out.read_text().strip())
    assert cwd.parent.resolve() == Path(tempfile.gettempdir()).resolve()
    assert cwd.name.startswith("orch-doctor-gate-")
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
