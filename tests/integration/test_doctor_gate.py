"""The gate check probes integration_test_command like the other gate commands (ADR-0028)."""

from __future__ import annotations

import os
import subprocess
from unittest.mock import Mock

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.adapters.git import vcs
from beads_orch.app import doctor
from beads_orch.app.doctor import make_context
from beads_orch.platform.config import C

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


@pytest.mark.req("REQ-176")
def test_req176_d_gate_integration_command_missing_program_fails(app):
    (line,) = _gate(test_command="true", integration_test_command="nosuchprog-xyz -q")
    assert (line.status, line.message) == ("fail", "nosuchprog-xyz not found after gate_setup")


@pytest.mark.req("REQ-176")
def test_req176_d_gate_integration_command_program_is_found(app):
    (line,) = _gate(test_command="true", integration_test_command="ls -q")
    assert (line.status, line.message) == ("ok", "true, ls found")


def test_gate_integration_command_equal_to_test_command_is_probed_once(app):
    (line,) = _gate(test_command="ls -q", integration_test_command="ls -q")
    assert (line.status, line.message) == ("ok", "ls found")


def test_req324_doctor_probes_rule(app):
    (line,) = _gate(
        test_command="true", gate_rules=[{"name": "docs", "command": "missing-tool docs"}]
    )
    assert (line.status, line.message) == (
        "fail",
        "missing-tool not found after gate_setup (gate_rules[docs])",
    )


def test_req324_doctor_rule_equal_to_test_command_probed_once(app, monkeypatch):
    probe = Mock(wraps=gate_adapter.probe_gate)
    monkeypatch.setattr(gate_adapter, "probe_gate", probe)
    (line,) = _gate(test_command="ls -q", gate_rules=[{"name": "docs", "command": "ls -q"}])
    probe.assert_called_once()
    assert probe.call_args.args[2] == "command -v ls >/dev/null"
    assert (line.status, line.message) == ("ok", "ls found")


@pytest.mark.parametrize(
    ("command", "program"),
    [
        ("touch pwned && make docs", "touch"),
        ("$(touch pwned)", None),
        ("make docs; touch pwned", "make"),
    ],
)
def test_req324_doctor_never_runs_rule_command(app, tmp_path, monkeypatch, command, program):
    probe = Mock(wraps=gate_adapter.probe_gate)
    monkeypatch.setattr(gate_adapter, "probe_gate", probe)
    monkeypatch.chdir(tmp_path)
    _gate(test_command="true", gate_rules=[{"name": "docs", "command": command}])
    probe_dirs = {call.args[1] for call in probe.call_args_list}
    assert len(probe_dirs) == 1
    scripts = [call.args[2] for call in probe.call_args_list]
    expected = ["command -v true >/dev/null"]
    if program is not None:
        expected.append(f"command -v {program} >/dev/null")
    assert scripts == expected
    assert not list(tmp_path.rglob("pwned"))
    assert not list(app.rglob("pwned"))


@pytest.mark.parametrize("command", ["$(x)", '"a b"'])
def test_req324_doctor_rule_without_program_warns(app, monkeypatch, command):
    probe = Mock(wraps=gate_adapter.probe_gate)
    monkeypatch.setattr(gate_adapter, "probe_gate", probe)
    (line,) = _gate(test_command="", gate_rules=[{"name": "docs", "command": command}])
    assert (line.status, line.message) == (
        "warn",
        "cannot take the first program of gate_rules[docs]",
    )
    probe.assert_not_called()


def test_req324_doctor_two_rules_same_program(app, monkeypatch):
    probe = Mock(wraps=gate_adapter.probe_gate)
    monkeypatch.setattr(gate_adapter, "probe_gate", probe)
    (line,) = _gate(
        test_command="",
        gate_rules=[
            {"name": "docs", "command": "nomake-xyz docs"},
            {"name": "lint", "command": "nomake-xyz lint"},
        ],
    )
    probe.assert_called_once()
    assert (line.status, line.message) == (
        "fail",
        "nomake-xyz not found after gate_setup (gate_rules[docs], gate_rules[lint])",
    )


@pytest.mark.req("REQ-170")
def test_req170_g_doctor_probe_sees_no_gate_variable(app, tmp_path):
    out = tmp_path / "seen"
    setup = f'echo "[$ORCH_GATE_SCOPE][$ORCH_GATE_CHANGED][$ORCH_GATE_REPORT]" > {out}'
    (line,) = _gate(test_command="ls -q", gate_setup=setup)
    assert line.status == "ok"
    assert out.read_text().strip() == "[][][]"


def test_gate_setup_runs_in_checkout_of_base_branch(app):
    (line,) = _gate(test_command="ls -q", gate_setup="ls; test -f orch.toml")
    assert (line.status, line.message) == ("ok", "ls found")


def test_gate_setup_failure_shows_bounded_cleaned_output_tail_and_directory(app):
    setup = (
        "for i in 1 2 3 4 5 6 7 8; do echo early-line-$i; done; "
        "echo \"mid $(printf 'x%.0s' $(seq 1 250))\"; "
        "printf 'ctl\\033[31mred\\n'; echo final-line; false"
    )
    (line,) = _gate(test_command="ls -q", gate_setup=setup)
    assert line.status == "fail"
    assert line.message.startswith("gate_setup failed (exit 1): ")
    assert "final-line" in line.message
    assert "early-line" not in line.message
    assert "\x1b" not in line.message
    assert len(line.message) <= len("gate_setup failed (exit 1): ") + 200
    assert line.hint.startswith("gate_setup ran in ")
    assert "_probe-" in line.hint


def test_overlapping_probe_checkouts_do_not_remove_each_other(app):
    port = vcs("app")
    with port.detached("develop", unique=True) as first:
        with port.detached("develop", unique=True) as second:
            assert first != second
            assert (first / "orch.toml").exists()
        assert not second.exists()
        assert (first / "orch.toml").exists()
    assert not first.exists()


def test_failed_probe_checkout_leaves_no_directory(app):
    port = vcs("app")
    with port.detached("develop", unique=True) as ok:
        parent = ok.parent
    before = set(parent.iterdir())
    with pytest.raises(subprocess.CalledProcessError):
        with port.detached("no-such-branch", unique=True):
            pass
    assert set(parent.iterdir()) == before
