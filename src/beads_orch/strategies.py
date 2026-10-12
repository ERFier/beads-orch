"""Agent strategies: the CLI-specific parts of an agent run (ADR-0015)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from . import config, hooks
from .config import ConfigError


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


def provider_of(tool: str) -> str:
    """The tool's `provider` key, else its strategy's default provider, else the tool's name."""
    p = config.tool_provider(tool)
    if p:
        return p
    s = hooks.STRATEGIES.get(config.tool_strategy(tool))
    return s.default_provider if s and s.default_provider else tool


def validate_strategies(cfg: config.Config) -> None:
    """Raise ConfigError for a tool whose `agent` names no registered strategy (after plugins)."""
    for name in cfg.tools:
        n = config.tool_strategy(name, cfg)
        if n not in hooks.STRATEGIES:
            raise ConfigError(
                f"orch.toml: [tools.{name}] agent names an unknown strategy {n!r}; "
                f"known: {sorted(hooks.STRATEGIES)}"
            )


if validate_strategies not in config.POST_LOAD_CHECKS:
    config.POST_LOAD_CHECKS.append(validate_strategies)
