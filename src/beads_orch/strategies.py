"""Agent strategies: the CLI-specific parts of an agent run (ADR-0015)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from . import hooks


@dataclass(frozen=True)
class Failure:
    cls: str  # "quota" | "network"
    detail: str  # matched line, sanitised and capped (Decision 2)
    until: datetime | None = None  # quota: parsed reset time (aware, UTC), else None


class Strategy:
    name = "generic"
    default_provider: str | None = None  # None: the tool's own name
    sessions = False  # passes a session id and can resume

    def env(self) -> dict[str, str]:
        return {}

    def command(self, cmd: list[str], prompt: str, session: str, resume: bool) -> list[str]:
        """argv: cmd with {prompt} replaced by prompt (generic ignores session/resume)."""
        return [c.replace("{prompt}", prompt) for c in cmd]

    def classify(self, stdout: str, stderr: str) -> Failure | None:
        return None


@hooks.strategy("generic")
class Generic(Strategy):
    name = "generic"
