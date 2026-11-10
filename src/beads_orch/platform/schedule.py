"""Machine-local schedule settings and validation."""

from __future__ import annotations

import hashlib
import os
import re
import socket
import stat
import sys
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from pathlib import Path
from typing import cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..core.text import one_line
from . import config, hooks
from .util import log

KINDS = ("tickets", "merges", "pipeline")
NAME_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
HOST_NAME_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")
MACHINE_ID_FILES = (Path("/etc/machine-id"), Path("/var/lib/dbus/machine-id"))
CPUINFO_PATH = Path("/proc/cpuinfo")
MEMINFO_PATH = Path("/proc/meminfo")
_CPUINFO_LIMIT = 256 * 1024
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class ScheduleError(ValueError):
    """An error formatted as `<file>: <key>: <problem>` on one printable line."""

    def __init__(self, path: Path, key: str, problem: str) -> None:
        message = f"{path}: {key}: {problem}"
        super().__init__("".join(ch if ch.isprintable() else "?" for ch in message))


@dataclass(frozen=True)
class Profile:
    name: str
    hold: tuple[str, ...] = ()
    gate_workers: int | None = None
    nice: int | None = None
    max_parallel: int | None = None
    max_gates: int | None = None
    memory_reserve_mb: int | None = None
    cpu_target: int | None = None
    gate_cpu_target: int | None = None
    notify: Mapping[str, Mapping[str, object]] = field(default_factory=dict)


@dataclass(frozen=True)
class Window:
    name: str
    days: frozenset[int]
    start: int
    end: int
    profile: str
    skip_dates: frozenset[date]


@dataclass(frozen=True)
class Settings:
    path: Path
    tz: tzinfo
    tz_name: str
    default_profile: str | None
    windows: tuple[Window, ...]
    profiles: Mapping[str, Profile]
    host_name: str | None = None


@dataclass(frozen=True)
class HostInfo:
    host: str | None
    source: str
    cpu_model: str | None
    mem_mb: int | None


@dataclass(frozen=True)
class Active:
    window: str | None = None
    profile: Profile | None = None
    hold: frozenset[str] = frozenset()
    gate_workers: int | None = None
    nice: int | None = None
    until: datetime | None = None
    next_window: str | None = None
    max_parallel: int = 1
    max_gates: int = 1
    memory_reserve_mb: int | None = None
    cpu_target: int | None = None
    gate_cpu_target: int | None = None


def _selection(settings: Settings, instant: datetime) -> tuple[str | None, Profile | None]:
    local = instant.astimezone(settings.tz)
    minute = local.hour * 60 + local.minute
    for window in settings.windows:
        start_day = local.date()
        if window.end < window.start:
            if minute < window.end:
                start_day -= timedelta(days=1)
            elif minute < window.start:
                continue
        elif not window.start <= minute < window.end:
            continue
        if start_day.weekday() in window.days and start_day not in window.skip_dates:
            return window.name, settings.profiles[window.profile]
    return None, settings.profiles.get(settings.default_profile or "")


def _edges(edge: datetime) -> set[datetime]:
    """Include both folds and any intervening clock jump at a wall-clock edge."""
    candidates = {edge.replace(fold=fold).astimezone(UTC) for fold in (0, 1)}
    if len(candidates) == 2:
        low, high = sorted(candidates)
        offset = low.astimezone(edge.tzinfo).utcoffset()
        # A jump can itself enter or leave a window whose edge is skipped or
        # repeated. Find that instant as well as the two edge occurrences.
        while high - low > timedelta(seconds=1):
            middle = low + timedelta(seconds=int((high - low).total_seconds()) // 2)
            if middle.astimezone(edge.tzinfo).utcoffset() == offset:
                low = middle
            else:
                high = middle
        candidates.add(high)
    return candidates


def active(settings: Settings | None, now: datetime) -> Active:
    """Select the current window and its next change, without I/O or a clock read."""
    if settings is None or now.tzinfo is None:
        return Active()
    try:
        local = now.astimezone(settings.tz)
        instant = now.astimezone(UTC)
        window, profile = _selection(settings, local)
        limit = (local + timedelta(days=8)).astimezone(UTC)
        edges: set[datetime] = set()
        # Include yesterday's overnight window and the last day's start edges.
        for offset in range(-1, 9):
            day = local.date() + timedelta(days=offset)
            for item in settings.windows:
                if day.weekday() not in item.days or day in item.skip_dates:
                    continue
                midnight = datetime.combine(day, time(), settings.tz)
                end = item.end + (1440 if item.end < item.start else 0)
                for minute in (item.start, end):
                    edge = midnight + timedelta(minutes=minute)
                    # Compare instants in UTC, including both occurrences of a
                    # repeated wall-clock edge on an autumn DST change day.
                    for candidate in _edges(edge):
                        if instant < candidate <= limit:
                            edges.add(candidate)
        until = None
        next_window = None
        for edge in sorted(edges):
            following_window, following_profile = _selection(settings, edge)
            if (following_window, following_profile) != (window, profile):
                until = edge.astimezone(settings.tz)
                next_window = following_window
                break
        return Active(
            window,
            profile,
            frozenset(profile.hold) if profile else frozenset(),
            profile.gate_workers if profile else None,
            profile.nice if profile else None,
            until,
            next_window,
            profile.max_parallel if profile and profile.max_parallel is not None else 1,
            profile.max_gates if profile and profile.max_gates is not None else 1,
            profile.memory_reserve_mb if profile else None,
            profile.cpu_target if profile else None,
            profile.gate_cpu_target if profile else None,
        )
    except (ValueError, OverflowError):
        # Even a datetime at the calendar's limits must not break a loop pass.
        return Active()


def _label(window: str | None, profile: Profile | None, *, details: bool = False) -> str:
    name = window or "no window"
    if profile is None:
        return f"{name} (no profile)"
    limits = []
    if details:
        if profile.hold:
            limits.append(f"hold {', '.join(profile.hold)}")
        if profile.gate_workers is not None:
            limits.append(f"gate_workers {profile.gate_workers}")
        if profile.nice is not None:
            limits.append(f"nice {profile.nice}")
        if profile.max_parallel is not None:
            limits.append(f"max_parallel {profile.max_parallel}")
        if profile.max_gates is not None:
            limits.append(f"max_gates {profile.max_gates}")
        if profile.memory_reserve_mb is not None:
            limits.append(f"memory_reserve_mb {profile.memory_reserve_mb}")
        if profile.cpu_target is not None:
            limits.append(f"cpu_target {profile.cpu_target} %")
        if profile.gate_cpu_target is not None:
            limits.append(f"gate_cpu_target {profile.gate_cpu_target} %")
    suffix = f": {'; '.join(limits)}" if limits else ""
    return f"{name} (profile {profile.name}{suffix})"


def describe(
    settings: Settings | None, act: Active, *, path: Path, error: str | None = None
) -> list[str]:
    """Format printable schedule status lines for status and doctor."""

    def clean(text: str) -> str:
        return one_line("".join(ch if ch.isprintable() else "?" for ch in text), len(text))

    host = _host_line(settings.host_name if settings is not None else None)
    if error is not None:
        return [f"Schedule: invalid ({clean(error)})", host]
    if settings is None:
        return [f"Schedule: none ({clean(str(path))} not found)", host]
    next_text = "none within 8 days"
    if act.until is not None:
        _, next_profile = _selection(settings, act.until)
        when = act.until.astimezone(settings.tz).strftime("%a %H:%M")
        next_text = f"{when} → {_label(act.next_window, next_profile)}"
    return [
        f"Schedule ({clean(str(path))}, {clean(settings.tz_name)}):",
        f"  now: {_label(act.window, act.profile, details=True)}",
        f"  next: {next_text}",
        host,
    ]


def _host_line(name: str | None) -> str:
    host, source = _host_id(name)
    if host is None:
        return "host unknown"
    text = {"named": "named", "machine-id": "from machine id"}.get(source, "from hostname")
    return f"host {host} ({text})"


def now() -> datetime:
    """The replaceable clock shared by status and doctor."""
    return datetime.now(UTC)


def config_file(
    var: str,
    filename: str,
    env: Mapping[str, str] | None = None,
    *,
    windows: bool | None = None,
) -> Path:
    """Locate a per-user config file using only the environment and, for XDG, home.

    An empty override variable `var` counts as unset.
    """
    if env is None:
        env = os.environ
    if windows is None:
        windows = sys.platform == "win32"
    if override := env.get(var):
        return Path(override)
    if windows:
        return Path(env["APPDATA"]) / "orch" / filename
    base = Path(xdg) if (xdg := env.get("XDG_CONFIG_HOME")) else Path.home() / ".config"
    return base / "orch" / filename


def settings_path(env: Mapping[str, str] | None = None, *, windows: bool | None = None) -> Path:
    """Locate settings using only the environment and, for the XDG fallback, home."""
    return config_file("ORCH_MACHINE_CONFIG", "machine.toml", env, windows=windows)


def _table(value: object, path: Path, key: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ScheduleError(path, key, "expected a table")
    return value


def _known(table: dict[str, object], allowed: tuple[str, ...], path: Path, key: str) -> None:
    for name in table:
        if name not in allowed:
            raise ScheduleError(path, f"{key}.{name}", "unknown key")


def _name(value: object, path: Path, key: str) -> str:
    if not isinstance(value, str) or NAME_RE.fullmatch(value) is None:
        raise ScheduleError(path, key, "expected a name matching [a-z0-9][a-z0-9_-]{0,39}")
    return value


def _strings(value: object, path: Path, key: str) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ScheduleError(path, key, "expected a list of strings")
    return value


def _integer(table: dict[str, object], name: str, path: Path, key: str) -> int | None:
    if name not in table:
        return None
    value = table[name]
    minimum, maximum = {
        "gate_workers": (1, None),
        "max_parallel": (1, None),
        "max_gates": (1, None),
        "memory_reserve_mb": (0, None),
        "cpu_target": (10, 100),
        "gate_cpu_target": (10, 100),
        "nice": (0, 19),
    }[name]
    if type(value) is not int or value < minimum or (maximum is not None and value > maximum):
        bounds = f"at least {minimum}" if maximum is None else f"between {minimum} and {maximum}"
        raise ScheduleError(path, f"{key}.{name}", f"expected an integer {bounds}")
    return value


def _time(value: object, path: Path, key: str, *, end: bool = False) -> int:
    if end and value == "24:00":
        return 1440
    if (
        not isinstance(value, str)
        or re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value) is None
    ):
        raise ScheduleError(path, key, "expected HH:MM (00:00–23:59, or 24:00 for to)")
    hour, minute = value.split(":")
    return int(hour) * 60 + int(minute)


def _profile_ref(value: object, profiles: Mapping[str, Profile], path: Path, key: str) -> str:
    name = _name(value, path, key)
    if name not in profiles:
        raise ScheduleError(path, key, f"undefined profile {name!r}")
    return name


def load(path: Path, data: Mapping[str, object] | None = None) -> Settings | None:
    """Read and check a settings file; a missing file means no schedule.

    `data` is the parsed machine file of a loaded config; it replaces reading the file.
    """
    if data is None:
        try:
            if not stat.S_ISREG(path.stat().st_mode):
                raise ScheduleError(path, "file", "expected a readable regular file")
            with path.open("rb") as stream:
                data = tomllib.load(stream)
        except FileNotFoundError:
            return None
        except (OSError, ValueError, RecursionError) as exc:
            raise ScheduleError(path, "file", str(exc)) from exc
    if not data:
        raise ScheduleError(path, "file", "the settings file is empty")

    host_name = None
    if "host" in data:
        host = _table(data["host"], path, "host")
        _known(host, ("name",), path, "host")
        if "name" in host:
            value = host["name"]
            if (
                not isinstance(value, str)
                or HOST_NAME_RE.fullmatch(value) is None
                or value == "unknown"
            ):
                raise ScheduleError(
                    path,
                    "host.name",
                    "expected 1–64 letters, digits, '.', '_' or '-', not 'unknown'",
                )
            host_name = value

    schedule = _table(data.get("schedule", {}), path, "schedule")
    _known(schedule, ("timezone", "default_profile", "windows"), path, "schedule")
    if "timezone" in schedule:
        zone = schedule["timezone"]
        if not isinstance(zone, str):
            raise ScheduleError(path, "schedule.timezone", "expected a time zone name")
        try:
            tz: tzinfo = ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ScheduleError(path, "schedule.timezone", f"invalid time zone {zone!r}") from exc
        tz_name = zone
    else:
        local = datetime.now().astimezone()
        tz = cast(tzinfo, local.tzinfo)
        tz_name = local.tzname() or "local"

    profiles = {}
    for name, value in _table(data.get("profiles", {}), path, "profiles").items():
        key = f"profiles.{name}"
        _name(name, path, key)
        table = _table(value, path, key)
        _known(
            table,
            (
                "hold",
                "gate_workers",
                "nice",
                "max_parallel",
                "max_gates",
                "memory_reserve_mb",
                "cpu_target",
                "gate_cpu_target",
                "notify",
            ),
            path,
            key,
        )
        hold = _strings(table.get("hold", []), path, f"{key}.hold")
        if any(kind not in KINDS for kind in hold) or len(set(hold)) != len(hold):
            raise ScheduleError(
                path, f"{key}.hold", "expected distinct tickets, merges or pipeline"
            )
        notify = table.get("notify", {})
        problems = config.check_notify_table(notify, f"{key}.notify")
        if problems:
            notify_key, problem = problems[0].split(": ", 1)
            raise ScheduleError(path, notify_key, problem)
        cpu_target = _integer(table, "cpu_target", path, key)
        gate_cpu_target = _integer(table, "gate_cpu_target", path, key)
        if cpu_target is not None and gate_cpu_target is not None and gate_cpu_target > cpu_target:
            raise ScheduleError(
                path,
                f"{key}.gate_cpu_target",
                f"expected an integer between 10 and {cpu_target}",
            )
        profiles[name] = Profile(
            name,
            tuple(hold),
            _integer(table, "gate_workers", path, key),
            _integer(table, "nice", path, key),
            _integer(table, "max_parallel", path, key),
            _integer(table, "max_gates", path, key),
            _integer(table, "memory_reserve_mb", path, key),
            cpu_target,
            gate_cpu_target,
            notify=cast(Mapping[str, Mapping[str, object]], notify),
        )
    default_profile = None
    if "default_profile" in schedule:
        default_profile = _profile_ref(
            schedule["default_profile"], profiles, path, "schedule.default_profile"
        )
    windows = []
    for name, value in _table(schedule.get("windows", {}), path, "schedule.windows").items():
        key = f"schedule.windows.{name}"
        _name(name, path, key)
        table = _table(value, path, key)
        _known(table, ("days", "from", "to", "profile", "skip_dates"), path, key)
        days = _strings(table.get("days"), path, f"{key}.days")
        if not days or any(day not in DAYS for day in days) or len(set(days)) != len(days):
            raise ScheduleError(path, f"{key}.days", "expected distinct weekdays mon–sun")
        start = _time(table.get("from"), path, f"{key}.from")
        end = _time(table.get("to"), path, f"{key}.to", end=True)
        if start == end:
            raise ScheduleError(path, f"{key}.to", "from and to must differ")
        profile = _profile_ref(table.get("profile", name), profiles, path, f"{key}.profile")
        skip_dates = set()
        for item in _strings(table.get("skip_dates", []), path, f"{key}.skip_dates"):
            try:
                if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", item) is None:
                    raise ValueError("expected YYYY-MM-DD")
                skip_dates.add(date.fromisoformat(item))
            except ValueError as exc:
                raise ScheduleError(path, f"{key}.skip_dates", f"invalid date {item!r}") from exc
        windows.append(
            Window(
                name,
                frozenset(DAYS.index(day) for day in days),
                start,
                end or 1440,
                profile,
                frozenset(skip_dates),
            )
        )
    return Settings(path, tz, tz_name, default_profile, tuple(windows), profiles, host_name)


_SETTINGS: Settings | None = None
_PATH: Path | None = None
_VERSION: tuple[int, int] | None = None
_CURRENT = Active()
_NO_PASS: tuple[str | None, str | None] = ("", "")
_LAST_NAMES: tuple[str | None, str | None] = _NO_PASS
_LAST_HOLD: frozenset[str] = frozenset()


def _version(path: Path) -> tuple[int, int] | None:
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    except OSError:
        return (-1, -1)
    return (info.st_mtime_ns, info.st_size)


def start(
    path: Path | None = None,
    data: Mapping[str, object] | None = None,
    version: tuple[int, int] | None = None,
) -> None:
    """Load the machine settings at `orch run` start; raises ScheduleError.

    `data` and `version` come from a loaded config's machine file (the version is taken
    before its read); without `data` the file is read and stat-ed here.
    """
    global _SETTINGS, _PATH, _VERSION
    target = path if path is not None else settings_path()
    if data is None:
        version = _version(target)
    settings = load(target, data)
    _SETTINGS, _PATH, _VERSION = settings, target, version


def reload_if_changed() -> None:
    """Re-load after a change of (mtime_ns, size) or of presence; never raises."""
    global _SETTINGS, _VERSION
    if _PATH is None:
        return
    loaded = config.C.layers if config.C.loaded else None
    if loaded is not None and loaded.machine_path == _PATH:
        # The config reload already re-read the machine file with every other layer.
        version, data = loaded.machine_version, loaded.machine_raw
    else:
        version, data = _version(_PATH), None
    if version == _VERSION:
        return
    _VERSION = version
    try:
        _SETTINGS = load(_PATH, data)
    except ScheduleError as exc:
        log(f"schedule reload failed: {exc}")


def update(now: datetime) -> Active:
    """Loop only: store the pass's Active and log a window or profile switch once."""
    global _CURRENT, _LAST_NAMES, _LAST_HOLD
    act = active(_SETTINGS, now)
    _CURRENT = act
    names = (act.window, act.profile.name if act.profile else None)
    if names != _LAST_NAMES and (_SETTINGS is not None or _LAST_NAMES != _NO_PASS):
        until = act.until.strftime("until %a %H:%M") if act.until else "no switch within 8 days"
        log(f"schedule: {names[0] or 'no window'} (profile {names[1] or 'none'}) {until}")
    _LAST_NAMES = names
    if act.hold != _LAST_HOLD:
        if act.hold:
            log(f"schedule: holding {', '.join(k for k in KINDS if k in act.hold)}")
        else:
            log("schedule: hold ended")
        _LAST_HOLD = act.hold
    return act


def current() -> Active:
    """The pass's Active; `Active()` outside `orch run`."""
    return _CURRENT


def _hash(value: str) -> str:
    return hashlib.sha256(b"beads-orch host\0" + value.encode()).hexdigest()[:12]


def _configured_name() -> str | None:
    """The `[host] name` of the settings this process loaded, else of one fresh load."""
    try:
        settings = _SETTINGS if _PATH is not None else load(settings_path())
    except (ScheduleError, OSError, ValueError, KeyError, RuntimeError):
        return None
    return settings.host_name if settings is not None else None


def _fallback_id() -> tuple[str | None, str]:
    for item in MACHINE_ID_FILES:
        try:
            if not stat.S_ISREG(item.stat().st_mode):
                continue
            with item.open("rb") as stream:
                line = stream.readline(65).decode("ascii", "replace").rstrip("\n")
        except OSError:
            continue
        if re.fullmatch(r"[0-9a-fA-F]{32}", line):
            return _hash(line), "machine-id"
    try:
        hostname = socket.gethostname()
        if hostname:
            return _hash(hostname), "hostname"
    except (OSError, UnicodeError):
        pass
    return None, "none"


def _host_id(name: str | None) -> tuple[str | None, str]:
    global _FALLBACK
    if name:
        return name, "named"
    if _FALLBACK is None:
        _FALLBACK = _fallback_id()
    return _FALLBACK


def _cpu_model() -> str | None:
    if not sys.platform.startswith("linux"):
        return None
    try:
        total = 0
        with CPUINFO_PATH.open("rb") as stream:
            while total < _CPUINFO_LIMIT:
                raw = stream.readline(_CPUINFO_LIMIT - total)
                if not raw:
                    break
                total += len(raw)
                key, sep, value = raw.decode("utf-8", "replace").partition(":")
                if sep and key.strip() == "model name":
                    text = "".join(ch for ch in value.strip() if ch.isprintable())
                    return text[:100] or None
    except (OSError, ValueError):
        pass
    return None


def _mem_mb() -> int | None:
    if not sys.platform.startswith("linux"):
        return None
    try:
        with MEMINFO_PATH.open("rb") as stream:
            for raw in stream:
                if raw.startswith(b"MemTotal:"):
                    fields = raw.decode("ascii", "replace").split()
                    return round(int(fields[1]) / 1024)
    except (OSError, ValueError, IndexError, OverflowError):
        pass
    return None


_HARDWARE: tuple[str | None, int | None] | None = None
_FALLBACK: tuple[str | None, str] | None = None


def host_info() -> HostInfo:
    """Host id and hardware readings; never raises. Readings are cached, the name is not."""
    global _HARDWARE
    host, source = _host_id(_configured_name())
    if _HARDWARE is None:
        _HARDWARE = (_cpu_model(), _mem_mb())
    return HostInfo(host, source, *_HARDWARE)


def usable_cpus() -> int | None:
    """CPUs this process may use, or None."""
    try:
        if (count := getattr(os, "process_cpu_count", None)) is not None:
            value = count()
        elif hasattr(os, "sched_getaffinity"):
            value = len(os.sched_getaffinity(0))
        else:
            value = os.cpu_count()
    except OSError:
        return None
    return value if isinstance(value, int) and value >= 1 else None


def reset() -> None:
    """Back to the empty state (tests)."""
    global _SETTINGS, _PATH, _VERSION, _CURRENT, _LAST_NAMES, _LAST_HOLD, _HARDWARE, _FALLBACK
    _HARDWARE = _FALLBACK = None
    _SETTINGS = _PATH = _VERSION = None
    _CURRENT = Active()
    _LAST_NAMES = _NO_PASS
    _LAST_HOLD = frozenset()


hooks.register_feature(
    hooks.Feature(
        "schedule-profiles",
        since="0.48.0",
        keys=(),
        docs="docs/guide/how/dispatch.md, docs/reference/configuration.md",
        summary="time windows pick a profile that limits and holds work",
        default_on=True,
        tunes=(
            "schedule",
            "profiles.*.hold",
            "profiles.*.gate_workers",
            "profiles.*.nice",
            "profiles.*.notify",
        ),
    ),
    module=__name__,
)
