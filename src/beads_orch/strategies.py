"""Agent strategies: the CLI-specific parts of an agent run (ADR-0015)."""

from __future__ import annotations

import io
import json
import math
import os
import re
import stat
import zoneinfo
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any, BinaryIO

from .platform import config, hooks, util
from .platform.config import ConfigError

MAX_PAUSE = timedelta(days=8)
_RESET_RE = re.compile(
    r"(?:(?P<mon>Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) "
    r"(?P<day>[1-9]|[12][0-9]|3[01]), )?"
    r"(?P<h>[1-9]|1[0-2])(?::(?P<mm>[0-5][0-9]))?(?P<ap>am|pm) \((?P<zone>[^()]{1,60})\)"
)
_ZONE_RE = re.compile(r"[A-Za-z_]+(?:/[A-Za-z_+-]+){0,2}")
_MONTHS = ("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec").split()


def _open_regular(path: Path) -> BinaryIO | None:
    """Open only a regular final component, without following a symlink or blocking."""
    fd = None
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
        fd = os.open(
            path,
            os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0),
        )
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        # Callers read through the bounded reader so read-ahead stays capped.
        stream = os.fdopen(fd, "rb", buffering=0)
        fd = None  # ownership transferred to stream
        return stream
    except OSError:
        return None
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


class _LimitedReader(io.RawIOBase):
    """Limit physical reads before buffering; the caller owns the underlying stream."""

    def __init__(self, stream: BinaryIO, max_bytes: int):
        self.stream = stream
        self.remaining = max_bytes

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:  # a writable bytes-like buffer (`Buffer` is 3.12+)
        if self.remaining <= 0:
            return 0
        data = self.stream.read(min(len(buffer), self.remaining))
        size = len(data)
        buffer[:size] = data
        self.remaining -= size
        return size


def read_jsonl(path: Path, max_bytes: int = 50 * 2**20, max_line: int = 2**20) -> Iterator[dict]:
    """Yield dictionary records from bounded, untrusted JSONL; unreadable data is skipped."""
    try:
        if path.stat().st_size > max_bytes:
            return
        stream = _open_regular(path)
        if stream is None:
            return
        # buffer and read chunks scale with the limits, so small limits mean small peaks
        buffer_size = max(1, min(65536, max(256, (max_line + 1) // 4), max_line + 1, max_bytes))
        with stream, io.BufferedReader(_LimitedReader(stream, max_bytes), buffer_size) as buffered:
            remaining = max_bytes
            discarding = False
            eof = False
            while remaining > 0 and not eof:
                line = bytearray()
                while len(line) <= max_line and remaining > 0 and not line.endswith(b"\n"):
                    chunk = buffered.readline(min(buffer_size, max_line + 1 - len(line), remaining))
                    if not chunk:
                        eof = True
                        break
                    remaining -= len(chunk)
                    line += chunk
                if not line:
                    break
                overlong = len(line) > max_line
                skip = discarding or overlong
                discarding = skip and not line.endswith(b"\n")
                if skip:
                    continue
                try:
                    record = json.loads(line.decode("utf-8"))
                except (ValueError, RecursionError, UnicodeDecodeError):
                    continue
                if isinstance(record, dict):
                    yield record
    except OSError:
        return


def claude_slug(cwd: Path) -> str:
    """Claude Code's project directory name for an absolute working directory."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(Path(cwd).resolve()))


# Reject implausible counts and cap aggregates so untrusted integers remain safe
# to serialize in the journal and to sum in metrics.
_MAX_COUNT = 10**15


def _count(v: object) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= _MAX_COUNT else None


def _cost(v: object) -> float | None:
    if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0:
        return None
    try:
        value = float(v)
    except OverflowError:
        return None
    return value if math.isfinite(value) else None


def _model(v: object) -> str | None:
    return v[:100] if isinstance(v, str) and v != "<synthetic>" else None


def _timestamp(v: object) -> datetime | None:
    if not isinstance(v, str):
        return None
    try:
        value = datetime.fromisoformat(v.removesuffix("Z") + ("+00:00" if v.endswith("Z") else ""))
    except ValueError:
        return None
    return value if value.tzinfo is not None else None


_USAGE_COUNTS = ("input", "cached_input", "cache_write", "output")


def _sum_usage(
    rows: Iterator[tuple[object, object]], fields: tuple[str | None, ...]
) -> dict | None:
    """Keep only checked counts and model names from tool-specific usage dictionaries."""
    totals = dict.fromkeys(_USAGE_COUNTS, 0)
    models = set()
    found = False
    for name, usage in rows:
        if not isinstance(usage, dict):
            continue
        for key, field in zip(_USAGE_COUNTS, fields, strict=True):
            count = _count(usage.get(field) if field is not None else None)
            if count is not None:
                totals[key] = min(_MAX_COUNT, totals[key] + count)
                found = True
        name = _model(name)
        if name is not None:
            models.add(name)
    if not found:
        return None
    return {**totals, "models": sorted(models)[:10], "cost_usd": None}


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
    probe_program: str | None = None  # the CLI the argv lists below are meant for
    version_argv: tuple[str, ...] | None = None  # appended to the tool's program; None: no probe
    login_argv: tuple[str, ...] | None = None  # appended to the tool's program; exit 0 = logged in
    login_help_word: str | None = (
        None  # probe login only when `<program> --help` lists this subcommand
    )
    login_hint: str | None = None  # the hint for a failed login probe

    def env(self) -> dict[str, str]:
        return {}

    def command(self, cmd: list[str], prompt: str, session: str, resume: bool) -> list[str]:
        """argv: cmd with {prompt} replaced by prompt (generic ignores session/resume)."""
        return [c.replace("{prompt}", prompt) for c in cmd]

    def classify(self, stdout: str, stderr: str) -> Failure | None:
        return None

    def transcript(
        self, session: str | None, cwd: Path, start: datetime, end: datetime
    ) -> Path | None:
        """The tool's own record of this run, if it can be named; never created or written."""
        return None

    def usage(self, transcript: Path, start: datetime, end: datetime) -> dict | None:
        """Usage of this run read from `transcript` as untrusted data, or None."""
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


_HOOK_TRACE = re.compile(r"hook: [A-Za-z]+( Completed)?")
_CODEX_COUNT = re.compile(r"[0-9][0-9,]*")


def _codex_last_line(text: str) -> str | None:
    """The last meaningful line of one codex output stream, or None if there is none.

    Walking back from the end, empty lines and hook-trace lines are skipped, and so is codex's
    footer in its exact shape: a count line directly after a `tokens used` line (empty lines
    allowed between). Nothing before the returned line is read.
    """
    lines = [line[:-1] if line.endswith("\r") else line for line in text.split("\n")]
    i = len(lines) - 1
    while i >= 0:
        line = lines[i]
        if not line.strip() or _HOOK_TRACE.fullmatch(line):
            i -= 1
            continue
        if _CODEX_COUNT.fullmatch(line):
            j = i - 1
            while j >= 0 and not lines[j].strip():
                j -= 1
            if j >= 0 and lines[j] == "tokens used":
                i = j - 1
                continue
        return line
    return None


@hooks.strategy("claude-code")
class ClaudeCode(Strategy):
    name = "claude-code"
    default_provider = "anthropic"
    default_family = "claude"
    sessions = True
    probe_program = "claude"
    version_argv = ("--version",)
    login_argv = ("auth", "status")
    login_help_word = "auth"
    login_hint = "run `claude auth login`"

    def usage(self, transcript: Path, start: datetime, end: datetime) -> dict | None:
        lower, upper = start - timedelta(seconds=5), end + timedelta(seconds=5)
        earliest = None
        cost = None
        messages = {}
        for record in read_jsonl(transcript):
            if not isinstance(record, dict):
                continue
            timestamp = _timestamp(record.get("timestamp"))
            if timestamp is not None and (earliest is None or timestamp < earliest):
                earliest = timestamp
            if record.get("type") == "cost-state":
                cost = record
            if record.get("type") != "assistant" or timestamp is None:
                continue
            message = record.get("message")
            if not isinstance(message, dict) or not lower <= timestamp <= upper:
                continue
            ident = message.get("id")
            if isinstance(ident, str) and ident:
                messages[ident] = (message.get("model"), message.get("usage"))
        if cost is not None and (earliest is None or earliest >= lower):
            usage = cost.get("modelUsage")
            if not isinstance(usage, dict):
                return None
            result = _sum_usage(
                iter(usage.items()),
                ("inputTokens", "cacheReadInputTokens", "cacheCreationInputTokens", "outputTokens"),
            )
            if result is not None:
                result["cost_usd"] = _cost(cost.get("totalCostUSD"))
            return result
        return _sum_usage(
            iter(messages.values()),
            (
                "input_tokens",
                "cache_read_input_tokens",
                "cache_creation_input_tokens",
                "output_tokens",
            ),
        )

    def transcript(
        self, session: str | None, cwd: Path, start: datetime, end: datetime
    ) -> Path | None:
        if not session:
            return None
        base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
        path = base / claude_slug(cwd) / f"{session}.jsonl"
        try:
            return path if stat.S_ISREG(os.lstat(path).st_mode) else None
        except OSError:
            return None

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


# The codex output literals that classify as quota (ADR-0016 Decision 4, amended by ADR-0100).
# Codex.classify reads only the last meaningful line of each stream (after hook-trace lines and
# the exact `tokens used` footer); that line must equal one of these literals. Add a literal only
# once its exact wording has been observed.
CODEX_QUOTA_LITERALS = frozenset(
    {
        "ERROR: Your workspace is out of credits. Ask your workspace owner to refill in order to "
        "continue.",
    }
)


@hooks.strategy("codex")
class Codex(Strategy):
    name = "codex"
    default_provider = "openai"
    default_family = "gpt"
    sessions = False
    probe_program = "codex"
    version_argv = ("--version",)
    login_argv = ("login", "status")
    login_hint = "run `codex login`"

    def usage(self, transcript: Path, start: datetime, end: datetime) -> dict | None:
        total = None
        model = None
        for record in read_jsonl(transcript):
            if not isinstance(record, dict):
                continue
            payload = record.get("payload")
            if not isinstance(payload, dict):
                continue
            if payload.get("type") == "token_count":
                info = payload.get("info")
                total = info.get("total_token_usage") if isinstance(info, dict) else None
            if record.get("type") == "turn_context":
                model = payload.get("model")
        result = _sum_usage(
            iter([(model, total)]), ("input_tokens", "cached_input_tokens", None, "output_tokens")
        )
        if result is not None:
            result["input"] = max(0, result["input"] - result["cached_input"])
            result["cache_write"] = 0
        return result

    def classify(self, stdout: str, stderr: str) -> Failure | None:
        """quota if the last meaningful line of stdout or of stderr is a literal; else None.

        Each stream is checked separately (ADR-0100). Hook-trace lines and the exact
        `tokens used` footer are skipped; nothing before the last line is read.
        """
        for text in (stdout, stderr):
            line = _codex_last_line(text)
            if line is not None and line in CODEX_QUOTA_LITERALS:
                return Failure("quota", sanitise(line))
        return None

    def transcript(
        self, session: str | None, cwd: Path, start: datetime, end: datetime
    ) -> Path | None:
        base = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"
        dates = {t.astimezone(tz).date() for t in (start, end) for tz in (None, UTC)}
        expected_cwd = str(Path(cwd).resolve())
        count = 0
        latest = None
        chosen = None
        for day in sorted(dates):
            directory = base / f"{day.year:04d}" / f"{day.month:02d}" / f"{day.day:02d}"
            try:
                with os.scandir(directory) as entries:
                    for entry in entries:
                        if not entry.name.endswith(".jsonl"):
                            continue
                        count += 1
                        if count > 1000:
                            util.log("codex transcript: too many session files")
                            return None
                        path = Path(entry.path)
                        stream = _open_regular(path)
                        if stream is None:
                            continue
                        try:
                            with (
                                stream,
                                io.BufferedReader(
                                    _LimitedReader(stream, 2**20 + 1), 65536
                                ) as buffered,
                            ):
                                line = buffered.readline(2**20 + 1)
                            if len(line) > 2**20:
                                continue
                            record = json.loads(line.decode("utf-8"))
                            if not isinstance(record, dict):
                                continue
                            timestamp = record.get("timestamp")
                            if not isinstance(timestamp, str):
                                continue
                            first = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                            if (
                                first.tzinfo is None
                                or not start - timedelta(seconds=5) <= first <= end
                            ):
                                continue
                            payload = record.get("payload")
                            if isinstance(payload, dict):
                                recorded_cwd = payload.get("cwd")
                                if isinstance(recorded_cwd, str) and recorded_cwd != expected_cwd:
                                    continue
                            if latest is None or first > latest:
                                latest, chosen = first, path
                        except (OSError, ValueError, RecursionError, UnicodeDecodeError):
                            continue
            except OSError:
                continue
        return chosen


def provider_of(tool: str) -> str:
    """The tool's `provider` key, else its strategy's default provider, else the tool's name."""
    p = config.tool_provider(tool)
    if p:
        return p
    s: Strategy | None = hooks.STRATEGIES.get(config.tool_strategy(tool))
    return s.default_provider if s and s.default_provider else tool


def family_of(tool: str) -> str | None:
    """The tool's `family` key, else its strategy's default_family, else None."""
    f = config.tool_family(tool)
    if f:
        return f
    s: Strategy | None = hooks.STRATEGIES.get(config.tool_strategy(tool))
    return s.default_family if s else None


def effective_family(tool: str, cfg: config.Config | None = None) -> str:
    """The tool's family, else its strategy's default family, else its provider, else its name.

    Never None and never raises: a name not in the configuration's `tools` returns the name.
    """
    if tool not in getattr(cfg or config.C, "tools", {}):
        return tool
    f = config.tool_family(tool, cfg)
    if f:
        return f
    s: Strategy | None = hooks.STRATEGIES.get(config.tool_strategy(tool, cfg))
    if s and s.default_family:
        return s.default_family
    p = config.tool_provider(tool, cfg)
    if p:
        return p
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
