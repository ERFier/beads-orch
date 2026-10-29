"""The gate check probes integration_test_command like the other gate commands (ADR-0028)."""

from __future__ import annotations

import os
from unittest.mock import Mock

import pytest

from beads_orch import doctor
from beads_orch.config import C
from beads_orch.doctor import make_context

pytestmark = pytest.mark.skipif(os.name == "nt", reason="uses POSIX shell scripts")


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
    probe = Mock(wraps=doctor.gitops.probe_gate)
    monkeypatch.setattr(doctor.gitops, "probe_gate", probe)
    (line,) = _gate(test_command="ls -q", gate_rules=[{"name": "docs", "command": "ls -q"}])
    probe.assert_called_once()
    assert probe.call_args.args[2] == "command -v ls >/dev/null"
    assert (line.status, line.message) == ("ok", "ls found")


@pytest.mark.req("REQ-170")
def test_req170_g_doctor_probe_sees_no_gate_variable(app, tmp_path):
    out = tmp_path / "seen"
    setup = f'echo "[$ORCH_GATE_SCOPE][$ORCH_GATE_CHANGED][$ORCH_GATE_REPORT]" > {out}'
    (line,) = _gate(test_command="ls -q", gate_setup=setup)
    assert line.status == "ok"
    assert out.read_text().strip() == "[][][]"
