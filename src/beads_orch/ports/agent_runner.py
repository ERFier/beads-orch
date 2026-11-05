"""The AgentRunner port: one headless coding-agent run."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ..core.units import UnitRef


@dataclass(frozen=True)
class AgentRequest:
    """What an agent run needs: the unit, the role, the tool, the prompt and the worktree."""

    unit: UnitRef
    role: str
    tool: str
    prompt: str
    worktree: Path


@dataclass(frozen=True)
class AgentOutcome:
    """How a run ended. `result_file` is untrusted; only known fields of it are ever used."""

    exit_code: int
    result_file: Path | None
    failure: str | None = None


class AgentRunner(Protocol):
    """Start an agent and wait for it."""

    def run(self, request: AgentRequest) -> AgentOutcome:
        """Run the agent once and return how it ended."""
        ...
