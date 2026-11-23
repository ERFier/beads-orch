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
from beads_orch.core.units import UnitKind, UnitRef
from beads_orch.platform.config import C
from beads_orch.ports.gate_runner import GateOutcome, GateRequest
from tests.fakes.gate import ScriptedGate

pytestmark = [pytest.mark.contract("gate"), pytest.mark.component("gate")]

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


@pytest.mark.req("REQ-693")
def test_req693_gate_command_first_test_line_wins():
    """A second TEST:-like line after the first never replaces it (ADR-0082)."""
    item = {"id": "t-1", "description": "Intro\ntest: first one\nTEST: second\n  Test: third"}
    assert gates.gate_command(item) == ("first one", "description")
    assert gates.test_line(item) == "first one"


@pytest.mark.req("REQ-693")
@pytest.mark.parametrize("value", [1, None, ["true"], {"a": 1}, True])
def test_req693_non_string_metadata_test_ignored(value, monkeypatch):
    """A non-string `metadata.test` is ignored and logged once per ticket; the TEST: line is used."""
    lines: list[str] = []
    monkeypatch.setattr(gates, "log", lines.append)
    monkeypatch.setattr(gates, "_NON_STRING_TEST_LOGGED", set())
    item = {"id": "t-9", "metadata": {"test": value}, "description": "TEST: a\nTEST: b"}
    for _ in range(3):
        assert gates.gate_command(item) == ("a", "description")
    assert lines == ["t-9: metadata test is not a string, ignored"]


@pytest.mark.req("REQ-692")
@pytest.mark.req("REQ-32")
def test_req692_custom_gate_shell_used(monkeypatch, checkout, tmp_path):
    """A gate runs through the configured gate_shell argv, with the script as its last argument."""
    log = tmp_path / "shell.log"
    wrapper = tmp_path / "myshell"
    wrapper.write_text(f'#!/bin/bash\nprintf "%s\\n" "$1" "$#" > {log}\nshift\nexec bash -c "$@"\n')
    wrapper.chmod(0o755)
    runner = _ticket_gate(monkeypatch, checkout, "touch ran-by-custom-shell", "")
    monkeypatch.setattr(C, "gate_shell", [str(wrapper), "--flag"], raising=False)
    request = GateRequest(
        UnitRef(UnitKind.TICKET, "db", "t-1"), "full", "touch ran-by-custom-shell", checkout
    )
    out = runner.run(request)
    assert out.passed is True
    flag, count = log.read_text().splitlines()
    assert (flag, count) == ("--flag", "2")  # the shell's own flag, then exactly one script
    assert (checkout / "ran-by-custom-shell").exists()
