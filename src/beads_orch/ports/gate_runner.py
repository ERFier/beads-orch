"""The GateRunner port: one acceptance gate run (attempt, integration or full scope)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ..core.units import UnitRef


@dataclass(frozen=True)
class GateRequest:
    """The unit, the gate scope, the command and the checkout to run it in."""

    unit: UnitRef
    scope: str
    command: str
    checkout: Path


@dataclass(frozen=True)
class GateOutcome:
    """Whether the gate passed, how long it took and, on failure, its class (env/code)."""

    passed: bool
    seconds: float
    failure: str | None = None
    why: str = ""  # the gate's message on failure
    full: bool = False  # the pass covers the repo's full command, unnarrowed


class GateRunner(Protocol):
    """Run a gate through the configured gate shell and backends."""

    def run(self, request: GateRequest) -> GateOutcome:
        """Run the gate once and return its outcome."""
        ...
