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
