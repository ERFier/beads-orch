"""One contract suite for the `GateRunner` port (REQ-695): the same cases run against
`app.gate.TicketGate` (temporary git repo, real gate composition) and `ScriptedGate`.

`TicketGate` runs the gate shell of the temporary checkout; `ScriptedGate` returns the outcome
the case expects and starts no process. The properties asserted are the port's: passed, the
failure class and a non-empty message on failure.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beads_orch.app import gate as gates
from beads_orch.config import C
from beads_orch.core.units import UnitKind, UnitRef
from beads_orch.ports.gate_runner import GateOutcome, GateRequest
from tests.fakes.gate import ScriptedGate

# case -> (test command, gate_setup, outcome the gate reports)
CASES = {
    "passing command": ("true", "", (True, None, "")),
    "failing command": ("false", "", (False, "code", "Acceptance gate failed")),
    "env failure of gate_setup": ("true", "false", (False, "env", "gate setup failed (exit 1)")),
}


def _git(path: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@e", "-c", "commit.gpgsign=false", *args],
        cwd=path,
        check=True,
        capture_output=True,
        text=True,
    )


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    """A temporary git repository with one commit on `main` (the gate's changed base)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "tracked").write_text("base\n")
    _git(repo, "add", "tracked")
    _git(repo, "commit", "-qm", "base")
    return repo


def _ticket_gate(monkeypatch, checkout: Path, command: str, setup: str) -> gates.TicketGate:
    """A `TicketGate` whose ticket carries `command` as its TEST: line and `setup` as gate_setup."""
    monkeypatch.setattr(C, "repos", {"db": {"gate_setup": setup}}, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "tmp_root", None, raising=False)
    issue = {"id": "t-1", "description": f"TEST: {command}"}
    state = {"index": {}, "tickets": {}, "reviews": {}, "wps": {}}
    return gates.TicketGate(state, "db", "t-1", issue, "main")


def _implementation(kind: str, case: str, monkeypatch, checkout: Path):
    """The `GateRunner` under test for one case, and the request to hand it."""
    command, setup, expected = CASES[case]
    if kind == "ticket":
        runner = _ticket_gate(monkeypatch, checkout, command, setup)
    else:
        runner = ScriptedGate([expected])
    request = GateRequest(UnitRef(UnitKind.TICKET, "db", "t-1"), "full", command, checkout)
    return runner, request


@pytest.fixture(params=["ticket", "scripted"])
def kind(request):
    return request.param


@pytest.mark.req("REQ-695")
def test_req695_same_case_both_implementations(kind, monkeypatch, checkout):
    runner, request = _implementation(kind, "failing command", monkeypatch, checkout)
    out = runner.run(request)
    assert isinstance(out, GateOutcome)
    assert out.passed is False
    assert out.failure == "code"
    assert out.why


@pytest.mark.req("REQ-695")
def test_req695_passing_command(kind, monkeypatch, checkout):
    runner, request = _implementation(kind, "passing command", monkeypatch, checkout)
    out = runner.run(request)
    assert (out.passed, out.failure) == (True, None)


@pytest.mark.req("REQ-695")
def test_req695_env_failure_of_gate_setup(kind, monkeypatch, checkout):
    runner, request = _implementation(kind, "env failure of gate_setup", monkeypatch, checkout)
    out = runner.run(request)
    assert (out.passed, out.failure) == (False, "env")
    assert out.why


@pytest.mark.req("REQ-695")
def test_req695_fake_starts_no_process(monkeypatch, checkout):
    def no_popen(*args, **kwargs):
        raise AssertionError("ScriptedGate must not start a process")

    monkeypatch.setattr(subprocess, "Popen", no_popen)
    fake = ScriptedGate([(False, "code", "red")])
    request = GateRequest(UnitRef(UnitKind.TICKET, "db", "t-1"), "full", "false", checkout)
    out = fake.run(request)
    assert (out.passed, out.failure, out.why) == (False, "code", "red")
    assert fake.requests == [request]
