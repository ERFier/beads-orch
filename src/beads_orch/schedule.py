"""Machine-local schedule settings and validation."""

from __future__ import annotations

import os
import re
import stat
import sys
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, tzinfo
from pathlib import Path
from typing import cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

KINDS = ("tickets", "merges", "pipeline")
NAME_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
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


def settings_path(env: Mapping[str, str] | None = None, *, windows: bool | None = None) -> Path:
    """Locate settings using only the environment and, for the XDG fallback, home."""
    if env is None:
        env = os.environ
    if windows is None:
        windows = sys.platform == "win32"
    if override := env.get("ORCH_MACHINE_CONFIG"):
        return Path(override)
    if windows:
        return Path(env["APPDATA"]) / "orch" / "machine.toml"
    base = Path(xdg) if (xdg := env.get("XDG_CONFIG_HOME")) else Path.home() / ".config"
    return base / "orch" / "machine.toml"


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
    minimum, maximum = (1, None) if name == "gate_workers" else (0, 19)
    if type(value) is not int or value < minimum or (maximum is not None and value > maximum):
        bounds = "at least 1" if maximum is None else "between 0 and 19"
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


def load(path: Path) -> Settings | None:
    """Read and check a settings file; a missing file means no schedule."""
    try:
        if not stat.S_ISREG(path.stat().st_mode):
            raise ScheduleError(path, "file", "expected a readable regular file")
        with path.open("rb") as stream:
            data = tomllib.load(stream)
    except FileNotFoundError:
        return None
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ScheduleError(path, "file", str(exc)) from exc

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
        _known(table, ("hold", "gate_workers", "nice"), path, key)
        hold = _strings(table.get("hold", []), path, f"{key}.hold")
        if any(kind not in KINDS for kind in hold) or len(set(hold)) != len(hold):
            raise ScheduleError(
                path, f"{key}.hold", "expected distinct tickets, merges or pipeline"
            )
        profiles[name] = Profile(
            name,
            tuple(hold),
            _integer(table, "gate_workers", path, key),
            _integer(table, "nice", path, key),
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
    return Settings(path, tz, tz_name, default_profile, tuple(windows), profiles)
