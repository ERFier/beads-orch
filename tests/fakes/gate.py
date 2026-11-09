"""`ScriptedGate`: a `GateRunner` that returns scripted outcomes and starts no process (REQ-695).

Design decision 6 of the gitops-gate-split change: each call pops the next `(passed, failure,
why)` from the script and records the request, so a unit test can drive a gate caller without a
checkout, a shell or a subprocess (ADR-0020).
"""

from __future__ import annotations

from collections.abc import Iterable

from beads_orch.ports.gate_runner import GateOutcome, GateRequest


class ScriptedGate:
    """Return the scripted outcomes in order; `requests` holds every request seen."""

    def __init__(self, script: Iterable[tuple[bool, str | None, str]]) -> None:
        self._script = list(script)
        self.requests: list[GateRequest] = []

    def run(self, request: GateRequest) -> GateOutcome:
        self.requests.append(request)
        if not self._script:
            raise AssertionError("ScriptedGate: no scripted outcome left")
        passed, failure, why = self._script.pop(0)
        return GateOutcome(passed, 0.0, failure, why)
