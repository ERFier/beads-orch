"""`_TestedGate` records the tested commit only for a full, unnarrowed passed gate (REQ-749 a)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beads_orch.app import merge
from beads_orch.ports.gate_runner import GateOutcome


class Runner:
    def __init__(self, out: GateOutcome) -> None:
        self.out = out

    def run(self, request):
        return self.out


@pytest.mark.req("REQ-749")
@pytest.mark.parametrize(
    ("out", "tested"),
    [
        (GateOutcome(True, 0.1, full=True), "abc"),
        (GateOutcome(True, 0.1, full=False), None),  # scope full, but a gate rule chose the command
        (GateOutcome(False, 0.1, "code", "red"), None),
    ],
)
def test_req749_a_tested_commit_only_after_a_full_unnarrowed_pass(monkeypatch, out, tested):
    monkeypatch.setattr(merge.gitops, "vcs", lambda db: SimpleNamespace(head=lambda at: "abc"))
    gate = merge._TestedGate(Runner(out), "db")
    assert gate.run(SimpleNamespace(scope="full", checkout=None)) is out
    assert gate.tested == tested
