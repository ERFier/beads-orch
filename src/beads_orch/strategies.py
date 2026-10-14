"""Agent strategies: the CLI-specific parts of an agent run (ADR-0015)."""

from __future__ import annotations

import re
import zoneinfo
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta

from . import config, hooks
from .config import ConfigError

MAX_PAUSE = timedelta(days=8)
_RESET_RE = re.compile(
    r"(?:(?P<mon>Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) "
    r"(?P<day>[1-9]|[12][0-9]|3[01]), )?"
    r"(?P<h>[1-9]|1[0-2])(?::(?P<mm>[0-5][0-9]))?(?P<ap>am|pm) \((?P<zone>[^()]{1,60})\)"
)
_ZONE_RE = re.compile(r"[A-Za-z_]+(?:/[A-Za-z_+-]+){0,2}")
_MONTHS = ("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec").split()


def parse_reset(when: str, now: datetime) -> datetime | None:
    """Aware UTC datetime of the stated reset, capped at now + 8 days; None if unreadable."""
    if len(when) > 60:
        return None
    m = _RESET_RE.fullmatch(when)
    if m is None:
        return None
    zone = m["zone"]
    if _ZONE_RE.fullmatch(zone) is None:
        return None
    try:
        tz = zoneinfo.ZoneInfo(zone)
        hour = int(m["h"]) % 12 + (12 if m["ap"] == "pm" else 0)
        minute = int(m["mm"] or 0)
        local = now.astimezone(tz)
        if m["mon"] is None:
            cand = datetime.combine(local.date(), time(hour, minute), tzinfo=tz)
            if cand <= local:
                nxt = local.date() + timedelta(days=1)
                cand = datetime.combine(nxt, time(hour, minute), tzinfo=tz)
        else:
            month = _MONTHS.index(m["mon"]) + 1
            day = int(m["day"])
            cand = datetime(local.year, month, day, hour, minute, tzinfo=tz)
            if cand < local - timedelta(days=1):
                cand = datetime(local.year + 1, month, day, hour, minute, tzinfo=tz)
        res = cand.astimezone(UTC)
        if res <= now:
            return None
        return min(res, now + MAX_PAUSE)
    except Exception:  # noqa: BLE001 - never raise (REQ-68)
        return None


@dataclass(frozen=True)
class Failure:
    cls: str  # "quota" | "network"
    detail: str  # matched line, sanitised and capped (Decision 2)
    until: datetime | None = None  # quota: parsed reset time (aware, UTC), else None


class Strategy:
    name = "generic"
    default_provider: str | None = None  # None: the tool's own name
    default_family: str | None = None  # None: unset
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


DETAIL_MAX = 300
_LIMIT_RE = re.compile(r"You've hit your (?:session|weekly) limit · resets (?P<when>.{1,60})")
_NETWORK_RE = re.compile(
    r"API Error: (?:Unable to connect to API \(ConnectionRefused\)"
    r"|Connection refused — a firewall or proxy may be blocking it \(ECONNREFUSED\)"
    r"|The socket connection was closed unexpectedly\..{0,200})"
)


def sanitise(line: str) -> str:
    """The first DETAIL_MAX characters of line, non-printable ones replaced by a space."""
    return "".join(c if c.isprintable() else " " for c in line[:DETAIL_MAX])


def now_utc() -> datetime:
    return datetime.now(UTC)


def _sole_line(text: str) -> str | None:
    """The only non-empty line of text, or None if there are none or several."""
    found: str | None = None
    for line in text.split("\n"):
        if line.endswith("\r"):
            line = line[:-1]
        if not line.strip():
            continue
        if found is not None:
            return None
        found = line
    return found


@hooks.strategy("claude-code")
class ClaudeCode(Strategy):
    name = "claude-code"
    default_provider = "anthropic"
    default_family = "claude"
    sessions = True

    def env(self) -> dict[str, str]:
        return {"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"}

    def command(self, cmd: list[str], prompt: str, session: str, resume: bool) -> list[str]:
        flags = ["--resume", session] if resume else ["--session-id", session]
        return super().command(cmd, prompt, session, resume) + flags

    def classify(self, stdout: str, stderr: str) -> Failure | None:
        line = _sole_line(stdout)
        if line is None:
            return None
        m = _LIMIT_RE.fullmatch(line)
        if m is not None:
            return Failure("quota", sanitise(line), parse_reset(m["when"], now_utc()))
        if _NETWORK_RE.fullmatch(line) is not None:
            return Failure("network", sanitise(line))
        return None


@hooks.strategy("codex")
class Codex(Strategy):
    name = "codex"
    default_provider = "openai"
    default_family = "gpt"
    sessions = False


def provider_of(tool: str) -> str:
    """The tool's `provider` key, else its strategy's default provider, else the tool's name."""
    p = config.tool_provider(tool)
    if p:
        return p
    s = hooks.STRATEGIES.get(config.tool_strategy(tool))
    return s.default_provider if s and s.default_provider else tool


def family_of(tool: str) -> str | None:
    """The tool's `family` key, else its strategy's default_family, else None."""
    f = config.tool_family(tool)
    if f:
        return f
    s = hooks.STRATEGIES.get(config.tool_strategy(tool))
    return s.default_family if s else None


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
