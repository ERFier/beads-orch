"""REQ-33 (preflight checks the configured gate shell) and REQ-34 (classifier names it literally).

One named test per lettered case of the threat model, plus the end-to-end classification with a
configured gate shell (ADR-0011 Decision 3). Offline: fake bd, fake agent, temp git repos.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch import preflight
from beads_orch.failures import classify_gate

pytestmark = pytest.mark.e2e

POSIX = pytest.mark.skipif(sys.platform == "win32", reason="symlinked shell is POSIX only")
SRC = str(Path(__file__).resolve().parents[1] / "src")


def _set_gate_shell(ws, shell_list):
    p = ws.sys / "orch.toml"
    items = ", ".join('"' + s.replace("\\", "\\\\") + '"' for s in shell_list)
    p.write_text(
        p.read_text(encoding="utf-8").replace(
            "[general]\n", f"[general]\ngate_shell = [{items}]\n", 1
        ),
        encoding="utf-8",
    )


def _orch(ws, *args, path=None):
    env = dict(os.environ)
    env["PYTHONPATH"] = SRC + os.pathsep + env.get("PYTHONPATH", "")
    if path is not None:
        env["PATH"] = path
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", *args],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )


def _mybash(tmp_path):
    link = tmp_path / "mybash"
    link.symlink_to(shutil.which("bash"))
    return link


def _ticket(ws, test_line):
    return ws.bd(
        "csaf-toolkit", "create", "Update readme", "-t", "docs", "-l", "role:arch",
        "-d", test_line, "-p", "1",
    )["id"]  # fmt: skip


def _state_ticket(ws, tid):
    import json

    f = ws.sys / ".orchestra" / "state.json"
    return json.loads(f.read_text()).get("tickets", {}).get(f"csaf-toolkit:{tid}")


# ------------------------------------------------------------------ REQ-33


def test_req33_a_missing_gate_shell_exits_2_for_run_and_approve(workspace, tmp_path):
    ws = workspace()
    missing = str(tmp_path / "missing-shell")
    _set_gate_shell(ws, [missing, "-lc"])
    tid = _ticket(ws, "TEST: true")
    before = ws.issues("csaf-toolkit")
    r_run = _orch(ws, "run", "--once")
    r_approve = _orch(ws, "approve", tid)
    for r in (r_run, r_approve):
        assert r.returncode == 2, r.stdout + r.stderr
        assert missing in r.stdout + r.stderr
    assert ws.issues("csaf-toolkit") == before


@POSIX
def test_req33_b_symlinked_shell_is_logged_and_path_without_bash_passes(workspace, tmp_path):
    ws = workspace()
    link = _mybash(tmp_path)
    _set_gate_shell(ws, [str(link), "-lc"])
    # a PATH holding only git, bd and agent (the fakes), with no bash on it
    only = tmp_path / "only"
    only.mkdir()
    for prog in ("git", "bd", "agent"):
        (only / prog).symlink_to(shutil.which(prog))
    r = _orch(ws, "run", "--once", path=str(only))
    out = r.stdout + r.stderr
    assert f"preflight: gate shell is {link}" in out
    assert "preflight:" not in out.replace(f"preflight: gate shell is {link}", "")
    assert "not found" not in out


def test_req33_c_bare_name_not_on_path_exits_2(workspace):
    ws = workspace()
    _set_gate_shell(ws, ["orch-no-such-shell-xyz", "-lc"])
    r = _orch(ws, "run", "--once")
    assert r.returncode == 2
    assert "gate shell orch-no-such-shell-xyz: not found" in r.stdout + r.stderr


@POSIX
def test_req33_d_probe_argv_is_resolved_shell_plus_configured_args(monkeypatch):
    calls = []

    def spy(argv, **kw):
        calls.append(argv)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(preflight.subprocess, "run", spy)
    cfg = SimpleNamespace(gate_shell=["bash", "--norc", "-c"])
    preflight.shell_check(cfg)
    resolved = preflight.resolve_gate_shell(cfg.gate_shell)
    assert resolved and os.path.isabs(resolved)
    assert calls == [[resolved, "--norc", "-c", "test -f .orch-preflight"]]


@POSIX
def test_req33_path_shell_must_be_executable_file(tmp_path):
    f = tmp_path / "sh"
    f.write_text("#!/bin/sh\n")
    f.chmod(0o644)
    assert preflight.resolve_gate_shell([str(f), "-c"]) is None
    assert preflight.resolve_gate_shell([str(tmp_path), "-c"]) is None
    f.chmod(0o755)
    assert preflight.resolve_gate_shell([str(f), "-c"]) == str(f)


@POSIX
def test_req33_probe_failure_names_configured_program(tmp_path, capsys):
    liar = tmp_path / "liar"
    liar.write_text("#!/bin/sh\nexit 1\n")
    liar.chmod(0o755)
    with pytest.raises(SystemExit) as e:
        preflight.shell_check(SimpleNamespace(gate_shell=[str(liar), "-c"]))
    assert e.value.code == 2
    assert f"gate shell {liar}: ignores working directory" in capsys.readouterr().out


# ------------------------------------------------------------------ REQ-34


def _classify(returncode, output, shell):
    # a variable, not a literal: ruff S604 mistakes the `shell` keyword for subprocess's
    return classify_gate(returncode, output, shell=shell)


def test_req34_a_configured_shell_name_is_env():
    assert _classify(1, "zsh: line 1: x: command not found", "/usr/bin/zsh") == "env"


def test_req34_b_second_line_is_code():
    out = "ok\nzsh: line 1: x: command not found"
    assert _classify(1, out, "/usr/bin/zsh") == "code"


@pytest.mark.parametrize("shell", ["bash.exe", "C:\\Git\\bin\\bash.exe"])
def test_req34_c_exe_suffix_stripped_and_reallowed(shell):
    assert classify_gate(1, "bash.exe: x: No such file or directory", shell=shell) == "env"
    assert classify_gate(1, "bash: x: No such file or directory", shell=shell) == "env"


def test_req34_d_dot_in_name_is_literal():
    assert _classify(1, "bxsh: x: command not found", "/opt/b.sh") == "code"
    assert _classify(1, "b.sh: x: command not found", "/opt/b.sh") == "env"


def test_req34_e_metacharacters_are_escaped():
    assert _classify(1, "anything: x: command not found", "/opt/.*") == "code"
    assert _classify(1, ".*: x: command not found", "/opt/.*") == "env"


@pytest.mark.parametrize(
    "returncode,output,expected",
    [
        (126, "", "env"),
        (127, "anything", "env"),
        (1, "bash: line 1: /x/activate: No such file or directory", "env"),
        (1, "bash: python: command not found", "env"),
        (1, "FAILED tests/test_foo.py::test_bar", "code"),
        (1, "FAILED x\nbash: line 1: /a: No such file or directory", "code"),
        (1, "", "code"),
        (0, "", "code"),
        (1, "bash.exe: /x: No such file or directory", "env"),
        (1, "\nbash: line 1: /x: No such file or directory", "env"),
        (1, "xbash: x: command not found", "code"),
        (1, "bash: x: command not found trailing", "code"),
    ],
)
def test_req34_f_default_shell_classifies_as_before(returncode, output, expected):
    assert classify_gate(returncode, output) == expected
    assert _classify(returncode, output, "bash") == expected


# ------------------------------------------------------------------ end to end


@POSIX
def test_e2e_configured_shell_missing_command_is_env_hold(workspace, tmp_path):
    ws = workspace()
    _set_gate_shell(ws, [str(_mybash(tmp_path)), "-lc"])
    tid = _ticket(ws, "TEST: _orch_missing_cmd_xyz_")
    ws.orch("run", "--once")
    assert "needs-human" in ws.issues("csaf-toolkit")[tid]["labels"]
    st = _state_ticket(ws, tid)
    assert st is not None and st["attempts"] == 0


@POSIX
def test_e2e_configured_shell_name_on_second_line_is_code(workspace, tmp_path):
    ws = workspace()
    _set_gate_shell(ws, [str(_mybash(tmp_path)), "-lc"])
    tid = _ticket(ws, "TEST: echo ok; echo 'mybash: line 1: x: command not found' >&2; exit 1")
    ws.orch("run", "--once")
    labels = ws.issues("csaf-toolkit")[tid]["labels"]
    assert "ready-to-merge" not in labels
    st = _state_ticket(ws, tid)
    assert st is not None and st["attempts"] >= 1
