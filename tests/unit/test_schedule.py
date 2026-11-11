"""Machine settings location and checked schedule data (no processes)."""

from __future__ import annotations

import os
import sys
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from beads_orch.platform import schedule
from beads_orch.platform.schedule import (
    Active,
    Profile,
    ScheduleError,
    Settings,
    Window,
    active,
    describe,
    load,
    settings_path,
)

EXAMPLE = """\
[schedule]
timezone = "Europe/Berlin"
default_profile = "off"

[schedule.windows.office]
days = ["mon", "tue", "wed", "thu", "fri"]
from = "08:00"
to = "18:00"
profile = "office"
skip_dates = ["2026-12-24"]

[profiles.office]
hold = ["merges", "pipeline"]
gate_workers = 2
nice = 10

[profiles.off]
"""


@pytest.mark.parametrize("windows", [False, True])
def test_req255_settings_path_environment_wins(tmp_path, monkeypatch, windows):
    override = tmp_path / "selected.toml"
    env = {
        "ORCH_MACHINE_CONFIG": str(override),
        "XDG_CONFIG_HOME": str(tmp_path / "xdg"),
        "APPDATA": str(tmp_path / "appdata"),
    }
    monkeypatch.setattr(Path, "home", lambda: pytest.fail("home is unnecessary"))
    assert settings_path(env, windows=windows) == override
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(override))
    assert settings_path() == override


@pytest.mark.parametrize(
    ("env", "windows", "base"),
    [
        ({"XDG_CONFIG_HOME": "xdg"}, False, "xdg"),
        ({"XDG_CONFIG_HOME": ""}, False, "home/.config"),
        ({}, False, "home/.config"),
        ({"APPDATA": "appdata", "XDG_CONFIG_HOME": "xdg"}, True, "appdata"),
        ({"ORCH_MACHINE_CONFIG": "", "XDG_CONFIG_HOME": "xdg"}, False, "xdg"),
        ({"ORCH_MACHINE_CONFIG": "", "APPDATA": "appdata"}, True, "appdata"),
    ],
)
def test_req255_settings_path_fallback(tmp_path, monkeypatch, env, windows, base):
    env = {key: str(tmp_path / value) if value else "" for key, value in env.items()}
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    assert settings_path(env, windows=windows) == tmp_path / base / "orch/machine.toml"


def test_req255_missing_file_is_none(tmp_path):
    assert load(tmp_path / "absent.toml") is None


def test_req255_schedule_in_orch_toml_is_not_read(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    config = workspace / "orch.toml"
    config.write_text(EXAMPLE, encoding="utf-8")
    monkeypatch.chdir(workspace)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    path = settings_path({}, windows=False)
    assert path == tmp_path / "home/.config/orch/machine.toml"
    assert path != config
    assert load(path) is None


@pytest.mark.parametrize(
    ("text", "key", "detail"),
    [
        ("[schedule]\nunknown = 1", "schedule.unknown", ""),
        (EXAMPLE.replace("days =", "unknown = 1\ndays ="), "schedule.windows.office.unknown", ""),
        (EXAMPLE.replace("hold =", "unknown = 1\nhold ="), "profiles.office.unknown", ""),
        (EXAMPLE.replace("hold =", "max_paralel = 2\nhold ="), "profiles.office.max_paralel", ""),
        (
            EXAMPLE.replace("hold =", "max_parallel = 0\nhold ="),
            "profiles.office.max_parallel",
            "at least 1",
        ),
        (
            EXAMPLE.replace("hold =", "max_gates = 0\nhold ="),
            "profiles.office.max_gates",
            "at least 1",
        ),
        (
            EXAMPLE.replace("hold =", "memory_reserve_mb = -1\nhold ="),
            "profiles.office.memory_reserve_mb",
            "at least 0",
        ),
        (
            EXAMPLE.replace("hold =", "cpu_target = 9\nhold ="),
            "profiles.office.cpu_target",
            "between 10 and 100",
        ),
        (
            EXAMPLE.replace("hold =", "cpu_target = 101\nhold ="),
            "profiles.office.cpu_target",
            "between 10 and 100",
        ),
        (
            EXAMPLE.replace("hold =", "cpu_target = 150\nhold ="),
            "profiles.office.cpu_target",
            "between 10 and 100",
        ),
        (
            EXAMPLE.replace("hold =", "gate_cpu_target = 9\nhold ="),
            "profiles.office.gate_cpu_target",
            "between 10 and 100",
        ),
        (
            EXAMPLE.replace("hold =", "gate_cpu_target = 101\nhold ="),
            "profiles.office.gate_cpu_target",
            "between 10 and 100",
        ),
        (
            EXAMPLE.replace("hold =", "gate_cpu_target = true\nhold ="),
            "profiles.office.gate_cpu_target",
            "between 10 and 100",
        ),
        (
            EXAMPLE.replace("hold =", "cpu_target = 80\ngate_cpu_target = 90\nhold ="),
            "profiles.office.gate_cpu_target",
            "80",
        ),
        (
            EXAMPLE.replace("hold =", "max_parallel = true\nhold ="),
            "profiles.office.max_parallel",
            "at least 1",
        ),
        (
            EXAMPLE.replace("hold =", "max_parallel = 1.5\nhold ="),
            "profiles.office.max_parallel",
            "at least 1",
        ),
        (EXAMPLE.replace("windows.office", "windows.Bad"), "schedule.windows.Bad", ""),
        (EXAMPLE.replace("profiles.office", "profiles.Bad"), "profiles.Bad", ""),
        (
            EXAMPLE.replace('["mon", "tue", "wed", "thu", "fri"]', '["Monday"]'),
            "schedule.windows.office.days",
            "",
        ),
        (
            EXAMPLE.replace('["mon", "tue", "wed", "thu", "fri"]', '["mon", "mon"]'),
            "schedule.windows.office.days",
            "",
        ),
        (
            EXAMPLE.replace('["mon", "tue", "wed", "thu", "fri"]', "[]"),
            "schedule.windows.office.days",
            "",
        ),
        (EXAMPLE.replace('"08:00"', '"25:00"'), "schedule.windows.office.from", ""),
        (EXAMPLE.replace('"08:00"', '"8:00"'), "schedule.windows.office.from", ""),
        (EXAMPLE.replace('"18:00"', '"08:00"'), "schedule.windows.office.to", ""),
        (
            EXAMPLE.replace('"08:00"', '"00:00"').replace('"18:00"', '"00:00"'),
            "schedule.windows.office.to",
            "",
        ),
        (EXAMPLE.replace("2026-12-24", "2026-02-30"), "schedule.windows.office.skip_dates", ""),
        (
            EXAMPLE.replace('profile = "office"', 'profile = "quiet"'),
            "schedule.windows.office.profile",
            "",
        ),
        (
            EXAMPLE.replace('default_profile = "off"', 'default_profile = "quiet"'),
            "schedule.default_profile",
            "",
        ),
        (EXAMPLE.replace('["merges", "pipeline"]', '["release"]'), "profiles.office.hold", ""),
        (
            EXAMPLE.replace('["merges", "pipeline"]', '["merges", "merges"]'),
            "profiles.office.hold",
            "",
        ),
        (
            EXAMPLE.replace("gate_workers = 2", "gate_workers = 0"),
            "profiles.office.gate_workers",
            "",
        ),
        (
            EXAMPLE.replace("gate_workers = 2", "gate_workers = true"),
            "profiles.office.gate_workers",
            "",
        ),
        (
            EXAMPLE.replace("gate_workers = 2", 'gate_workers = "2"'),
            "profiles.office.gate_workers",
            "",
        ),
        (
            EXAMPLE.replace("gate_workers = 2", "gate_workers = 2.5"),
            "profiles.office.gate_workers",
            "",
        ),
        (EXAMPLE.replace("nice = 10", "nice = 20"), "profiles.office.nice", ""),
        (EXAMPLE.replace("nice = 10", "nice = -1"), "profiles.office.nice", ""),
        (EXAMPLE.replace("nice = 10", "nice = true"), "profiles.office.nice", ""),
        (EXAMPLE.replace("nice = 10", 'nice = "10"'), "profiles.office.nice", ""),
        (EXAMPLE.replace("nice = 10", "nice = 1.5"), "profiles.office.nice", ""),
        (EXAMPLE.replace("Europe/Berlin", "Mars/Base"), "schedule.timezone", "Mars/Base"),
        (
            EXAMPLE.replace("Europe/Berlin", "../../etc/passwd"),
            "schedule.timezone",
            "../../etc/passwd",
        ),
        (EXAMPLE.replace("Europe/Berlin", "/etc/localtime"), "schedule.timezone", "/etc/localtime"),
        ("[schedule", "file", ""),
        (None, "file", ""),
    ],
    ids=[
        "schedule-key",
        "window-key",
        "profile-key",
        "profile-key-typo",
        "parallel-zero",
        "gates-zero",
        "memory-negative",
        "cpu-low",
        "cpu-high",
        "cpu-150",
        "gate-cpu-low",
        "gate-cpu-high",
        "gate-cpu-bool",
        "gate-cpu-above-cpu",
        "parallel-bool",
        "parallel-float",
        "window-name",
        "profile-name",
        "weekday",
        "weekday-repeated",
        "days-empty",
        "time-hour",
        "time-padding",
        "equal-times",
        "equal-midnight",
        "skip-date",
        "undefined-profile",
        "undefined-default",
        "hold-kind",
        "hold-repeated",
        "workers-zero",
        "workers-bool",
        "workers-string",
        "workers-float",
        "nice-high",
        "nice-negative",
        "nice-bool",
        "nice-string",
        "nice-float",
        "timezone-unknown",
        "timezone-traversal",
        "timezone-absolute",
        "toml",
        "directory",
    ],
)
def test_req256_rejected(tmp_path, text, key, detail):
    path = tmp_path / "machine.toml"
    if text is None:
        path.mkdir()
    else:
        path.write_text(text, encoding="utf-8")
    with pytest.raises(ScheduleError) as caught:
        load(path)
    message = str(caught.value)
    assert message.startswith(f"{path}: {key}:")
    assert detail in message


def test_req256_valid_file_loads(tmp_path):
    path = tmp_path / "machine.toml"
    path.write_text(EXAMPLE, encoding="utf-8")
    assert load(path) == Settings(
        path,
        ZoneInfo("Europe/Berlin"),
        "Europe/Berlin",
        "off",
        (
            Window(
                "office", frozenset(range(5)), 480, 1080, "office", frozenset({date(2026, 12, 24)})
            ),
        ),
        {"office": Profile("office", ("merges", "pipeline"), 2, 10), "off": Profile("off")},
    )
    # Every valid endpoint, including midnight's normalised representation.
    for start, end, expected in [
        ("08:00", "24:00", 1440),
        ("22:00", "00:00", 1440),
        ("00:00", "24:00", 1440),
    ]:
        text = EXAMPLE.replace('to = "18:00"', f'to = "{end}"').replace(
            'from = "08:00"', f'from = "{start}"'
        )
        text = text.replace('profile = "office"\n', "").replace('timezone = "Europe/Berlin"\n', "")
        path.write_text(text, encoding="utf-8")
        settings = load(path)
        assert settings is not None
        assert settings.windows[0].end == expected
        assert settings.windows[0].profile == "office"
        local = datetime.now().astimezone()
        assert settings.tz == local.tzinfo
        assert settings.tz_name == (local.tzname() or "local")


def test_req346_profile_notify_settings_load(tmp_path):
    path = tmp_path / "machine.toml"
    path.write_text("[profiles.night.notify.info]\nenabled = false\n", encoding="utf-8")

    settings = load(path)

    assert settings is not None
    assert settings.profiles["night"].notify == {"info": {"enabled": False}}


def test_req346_profile_without_notify_is_empty(tmp_path):
    path = tmp_path / "machine.toml"
    path.write_text('[profiles.night]\nhold = ["merges"]\n', encoding="utf-8")

    settings = load(path)

    assert settings is not None
    assert settings.profiles["night"].notify == {}


def test_req346_unknown_profile_notify_event_names_file_and_key(tmp_path):
    path = tmp_path / "machine.toml"
    path.write_text("[profiles.night.notify.merge-blokced]\nenabled = false\n", encoding="utf-8")

    with pytest.raises(ScheduleError) as caught:
        load(path)

    assert str(caught.value).startswith(f"{path}: profiles.night.notify.merge-blokced:")


@pytest.mark.parametrize(
    ("max_parallel", "max_gates", "memory_reserve_mb", "cpu_target", "gate_cpu_target"),
    [(2, 1, 512, 90, 60), (1, 1, 0, 10, None), (1, 1, 0, 100, None)],
)
def test_req256_parallel_limits_accepted(
    tmp_path, max_parallel, max_gates, memory_reserve_mb, cpu_target, gate_cpu_target
):
    path = tmp_path / "machine.toml"
    limits = {
        "max_parallel": max_parallel,
        "max_gates": max_gates,
        "memory_reserve_mb": memory_reserve_mb,
        "cpu_target": cpu_target,
        "gate_cpu_target": gate_cpu_target,
    }
    text = "".join(f"{key} = {value}\n" for key, value in limits.items() if value is not None)
    path.write_text(EXAMPLE.replace("hold =", text + "hold ="), encoding="utf-8")
    settings = load(path)
    assert settings is not None
    act = active(settings, datetime(2026, 10, 20, 9, 30, tzinfo=settings.tz))
    assert act.profile == settings.profiles["office"]
    for key, value in limits.items():
        assert getattr(settings.profiles["office"], key) == value
        assert getattr(act, key) == value


@pytest.mark.parametrize(("cpu_target", "gate_cpu_target"), [(None, 60), (60, 60)])
def test_req256_gate_cpu_target_without_or_equal_cpu_target_loads(
    tmp_path, cpu_target, gate_cpu_target
):
    path = tmp_path / "machine.toml"
    values = f"gate_cpu_target = {gate_cpu_target}\n"
    if cpu_target is not None:
        values = f"cpu_target = {cpu_target}\n" + values
    path.write_text(EXAMPLE.replace("hold =", values + "hold ="), encoding="utf-8")

    settings = load(path)

    assert settings is not None
    profile = settings.profiles["office"]
    assert profile.cpu_target == cpu_target
    assert profile.gate_cpu_target == gate_cpu_target


@pytest.mark.parametrize(
    "value", ['"60"', "60.5", "-1", "-60"], ids=["str", "float", "neg", "neg60"]
)
def test_req256_gate_cpu_target_non_integer_or_negative_rejected(tmp_path, value):
    path = tmp_path / "machine.toml"
    path.write_text(
        EXAMPLE.replace("hold =", f"gate_cpu_target = {value}\nhold ="), encoding="utf-8"
    )
    with pytest.raises(ScheduleError) as caught:
        load(path)
    assert "profiles.office.gate_cpu_target" in str(caught.value)


def test_req256_gate_cpu_target_check_holds_per_profile(tmp_path):
    path = tmp_path / "machine.toml"
    text = EXAMPLE.replace("hold =", "cpu_target = 50\nhold =") + (
        "\n[profiles.other]\nmax_parallel = 1\ngate_cpu_target = 90\n"
    )
    path.write_text(text, encoding="utf-8")

    settings = load(path)

    assert settings is not None
    assert settings.profiles["office"].cpu_target == 50
    assert settings.profiles["office"].gate_cpu_target is None
    assert settings.profiles["other"].cpu_target is None
    assert settings.profiles["other"].gate_cpu_target == 90


def test_req256_key_with_escape_is_printable(tmp_path):
    path = tmp_path / "machine.toml"
    path.write_text('[schedule]\n"a\\u001b[2Jb" = 1', encoding="utf-8")
    with pytest.raises(ScheduleError) as caught:
        load(path)
    message = str(caught.value)
    assert message.startswith(f"{path}: schedule.a?[2Jb:")
    assert message.isprintable()
    assert "\x1b" not in message


@pytest.fixture
def office_settings(tmp_path):
    path = tmp_path / "machine.toml"
    path.write_text(EXAMPLE, encoding="utf-8")
    return load(path)


@pytest.mark.parametrize(
    ("case", "instant", "window", "profile", "until", "next_window"),
    [
        ("inside", "2026-10-20T09:30", "office", "office", "2026-10-20T18:00", None),
        ("end-exclusive", "2026-10-20T18:00", None, "off", "2026-10-21T08:00", "office"),
        ("overnight", "2026-10-24T05:59", "night", "office", "2026-10-24T06:00", None),
        ("overnight-end", "2026-10-24T06:00", None, "off", "2026-10-30T22:00", "night"),
        ("skipped", "2026-12-24T10:00", None, "off", "2026-12-25T08:00", "office"),
        ("overlap", "2026-10-20T09:30", "office", "office", "2026-10-20T18:00", "second"),
    ],
)
def test_req257_window_selection(
    office_settings, case, instant, window, profile, until, next_window
):
    settings = office_settings
    if case.startswith("overnight"):
        settings = replace(
            settings,
            windows=(Window("night", frozenset({4}), 1320, 360, "office", frozenset()),),
        )
    elif case == "overlap":
        settings = replace(
            settings,
            windows=settings.windows
            + (Window("second", frozenset(range(5)), 540, 1200, "off", frozenset()),),
        )
    act = active(settings, datetime.fromisoformat(instant).replace(tzinfo=settings.tz))
    expected_profile = settings.profiles[profile]
    assert act == Active(
        window,
        expected_profile,
        frozenset(expected_profile.hold),
        expected_profile.gate_workers,
        expected_profile.nice,
        datetime.fromisoformat(until).replace(tzinfo=settings.tz),
        next_window,
    )
    # Inputs in a different zone still select the same instant and local edges.
    assert (
        active(
            settings, datetime.fromisoformat(instant).replace(tzinfo=settings.tz).astimezone(UTC)
        )
        == act
    )


def test_req257_system_zone_when_timezone_absent(tmp_path, monkeypatch):
    from beads_orch.platform import schedule

    zone = ZoneInfo("Asia/Tokyo")

    class LocalDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 10, 20, 9, 30, tzinfo=zone)

        def astimezone(self, tz=None):
            return super().astimezone(zone if tz is None else tz)

    monkeypatch.setattr(schedule, "datetime", LocalDatetime)
    path = tmp_path / "machine.toml"
    path.write_text(EXAMPLE.replace('timezone = "Europe/Berlin"\n', ""), encoding="utf-8")
    settings = load(path)
    assert settings.tz == zone
    act = active(settings, datetime(2026, 10, 20, 0, 30, tzinfo=UTC))
    assert act.window == "office"
    assert act.until == datetime(2026, 10, 20, 18, tzinfo=zone)


@pytest.mark.parametrize("day", ["2026-03-29", "2026-10-25"])
@pytest.mark.parametrize(("hour", "window", "until_hour"), [(0, None, 8), (8, "office", 18)])
def test_req257_dst_change_day_europe_berlin(office_settings, day, hour, window, until_hour):
    settings = replace(
        office_settings,
        windows=(replace(office_settings.windows[0], days=frozenset(range(7))),),
    )
    instant = datetime.fromisoformat(day).replace(hour=hour, tzinfo=settings.tz)
    act = active(settings, instant)
    assert act.window == window
    expected = instant.replace(hour=until_hour)
    assert act.until == expected
    assert act.until.astimezone(UTC) == expected.astimezone(UTC)
    assert act.next_window == ("office" if window is None else None)


def test_req257_no_switch_within_8_days(office_settings):
    settings = replace(
        office_settings,
        windows=(Window("always", frozenset(range(7)), 0, 1440, "office", frozenset()),),
    )
    act = active(settings, datetime(2026, 10, 20, 9, 30, tzinfo=settings.tz))
    assert act.window == "always"
    assert act.until is None
    assert act.next_window is None
    assert describe(settings, act, path=settings.path)[2] == "  next: none within 8 days"


def test_req257_no_settings():
    assert active(None, datetime(2026, 10, 20, tzinfo=UTC)) == Active()
    assert Active().max_parallel == 1
    assert Active().max_gates == 1


@pytest.fixture
def no_host(tmp_path, monkeypatch):
    """No host source: the describe host line is `host unknown`."""
    schedule.reset()
    missing = (tmp_path / "machine-id", tmp_path / "dbus-machine-id")
    monkeypatch.setattr(schedule, "MACHINE_ID_FILES", missing)
    monkeypatch.setattr(schedule.socket, "gethostname", lambda: "")
    yield
    schedule.reset()


def test_req262_describe_example(office_settings, no_host):
    path = Path("/home/u/.config/orch/machine.toml")
    act = active(office_settings, datetime(2026, 10, 19, 9, 30, tzinfo=office_settings.tz))
    assert describe(office_settings, act, path=path) == [
        "Schedule (/home/u/.config/orch/machine.toml, Europe/Berlin):",
        "  now: office (profile office: hold merges, pipeline; gate_workers 2; nice 10)",
        "  next: Mon 18:00 → no window (profile off)",
        "host unknown",
    ]


@pytest.mark.parametrize("resources", [False, True])
def test_req262_describe_limits_shown(office_settings, resources):
    profile = replace(
        office_settings.profiles["office"],
        max_parallel=2,
        max_gates=1,
        memory_reserve_mb=512 if resources else None,
        cpu_target=90 if resources else None,
        gate_cpu_target=60 if resources else None,
    )
    settings = replace(office_settings, profiles={**office_settings.profiles, "office": profile})
    act = active(settings, datetime(2026, 10, 19, 9, 30, tzinfo=settings.tz))
    limits = "max_parallel 2; max_gates 1"
    if resources:
        limits += "; memory_reserve_mb 512; cpu_target 90 %; gate_cpu_target 60 %"
    assert describe(settings, act, path=settings.path)[1] == (
        f"  now: office (profile office: hold merges, pipeline; gate_workers 2; nice 10; {limits})"
    )


@pytest.mark.parametrize("default", [None, "off"])
def test_req262_describe_outside_window(office_settings, default):
    settings = replace(office_settings, default_profile=default)
    act = active(settings, datetime(2026, 10, 20, 18, tzinfo=settings.tz))
    profile_text = "profile off" if default else "no profile"
    assert describe(settings, act, path=settings.path)[1] == f"  now: no window ({profile_text})"


@pytest.mark.parametrize(
    ("path", "error", "expected"),
    [
        ("/config/machine.toml", None, "Schedule: none (/config/machine.toml not found)"),
        ("/config/\x1b.toml", None, "Schedule: none (/config/?.toml not found)"),
        (
            "/config/machine.toml",
            "/config/machine.toml: schedule.timezone: unknown zone",
            "Schedule: invalid (/config/machine.toml: schedule.timezone: unknown zone)",
        ),
        (
            "/config/machine.toml",
            "/config/\x1b.toml: schedule.\x1b: bad\nvalue",
            "Schedule: invalid (/config/?.toml: schedule.?: bad?value)",
        ),
    ],
)
def test_req262_describe_missing_invalid(path, error, expected, no_host):
    assert describe(None, Active(), path=Path(path), error=error) == [expected, "host unknown"]


def test_req337_status_host(tmp_path, monkeypatch):
    monkeypatch.setattr(
        schedule,
        "MACHINE_ID_FILES",
        (tmp_path / "machine-id", tmp_path / "dbus-machine-id"),
    )
    monkeypatch.setattr(schedule.socket, "gethostname", lambda: "96897809c8ff")
    path = tmp_path / "machine.toml"
    lines = describe(None, Active(), path=path)
    assert len(lines[-1].split()[1]) == 12
    assert "from hostname" in lines[-1]
    assert "96897809c8ff" not in lines[-1]

    path.write_text('[host]\nname = "xeon-vm"\n', encoding="utf-8")
    settings = load(path)
    assert settings is not None
    assert (
        describe(settings, active(settings, schedule.now()), path=path)[-1]
        == "host xeon-vm (named)"
    )


@pytest.fixture
def loop_schedule(tmp_path, monkeypatch):
    path = tmp_path / "machine.toml"
    path.write_text(EXAMPLE, encoding="utf-8")
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(path))
    lines: list[str] = []
    monkeypatch.setattr(schedule, "log", lines.append)
    schedule.reset()
    yield path, lines
    schedule.reset()


def _at(day: int, hour: int) -> datetime:
    return datetime(2026, 10, day, hour, 0, tzinfo=ZoneInfo("Europe/Berlin"))


def test_req258_current_before_update_is_empty(loop_schedule):
    assert schedule.current() == Active()


def test_req258_switch_logged_once(loop_schedule):
    _, lines = loop_schedule
    schedule.start()
    schedule.update(_at(20, 7))
    for hour in (9, 10, 11):
        schedule.update(_at(20, hour))
    switches = [line for line in lines if "office" in line]
    assert len(switches) == 1
    assert switches[0].endswith("office (profile office) until Tue 18:00")
    assert lines[2:] == ["schedule: holding merges, pipeline"]
    schedule.update(_at(20, 19))  # after the window: the hold ends once
    schedule.update(_at(20, 20))
    assert lines[3:] == [
        "schedule: no window (profile off) until Wed 08:00",
        "schedule: hold ended",
    ]


def _bump_mtime(path):
    """Edits within one filesystem timestamp tick with equal size share a version; separate them."""
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))


def test_req258_file_edited_while_running(loop_schedule):
    path, _ = loop_schedule
    schedule.start()
    assert schedule.update(_at(20, 9)).nice == 10
    path.write_text(EXAMPLE.replace("nice = 10", "nice = 5\n"), encoding="utf-8")
    _bump_mtime(path)
    schedule.reload_if_changed()
    assert schedule.update(_at(20, 9)).nice == 5


def test_req258_broken_file_on_reload_keeps_last_valid(loop_schedule):
    path, lines = loop_schedule
    schedule.start()
    schedule.update(_at(20, 9))
    path.write_text("[schedule\n", encoding="utf-8")
    schedule.reload_if_changed()
    schedule.update(_at(20, 9))
    assert schedule.current().profile is not None
    assert schedule.current().profile.name == "office"
    failed = [line for line in lines if "schedule reload failed" in line]
    assert len(failed) == 1 and str(path) in failed[0]
    before = list(lines)
    schedule.reload_if_changed()
    schedule.update(_at(20, 10))
    assert lines == before


def test_req258_removed_file_means_no_schedule(loop_schedule):
    path, _ = loop_schedule
    schedule.start()
    schedule.update(_at(20, 9))
    path.unlink()
    schedule.reload_if_changed()
    assert schedule.update(_at(20, 9)) == Active()
    assert schedule.current() == Active()


def test_req258_deeply_nested_file_is_a_schedule_error(loop_schedule):
    path, lines = loop_schedule
    nested = "x=" + "[" * 5000 + "]" * 5000
    schedule.start()
    schedule.update(_at(20, 9))
    path.write_text(nested, encoding="utf-8")
    schedule.reload_if_changed()
    schedule.update(_at(20, 9))
    assert schedule.current().profile is not None
    assert schedule.current().profile.name == "office"
    assert len([line for line in lines if "schedule reload failed" in line]) == 1
    with pytest.raises(schedule.ScheduleError):
        schedule.start()


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ('[profiles.p]\ngate_workers = "2; rm -rf ~"\n', "profiles.p.gate_workers"),
        ("[profiles.p]\ngate_workers = 1e9\n", "profiles.p.gate_workers"),
        ('[profiles.p]\nhold = "merges"\n', "profiles.p.hold"),
        ('[profiles.p]\nhold = ["tickets; x"]\n', "profiles.p.hold"),
        (
            '[profiles.p]\n[schedule.windows."../x"]\ndays = ["mon"]\nfrom = "01:00"\n'
            'to = "02:00"\nprofile = "p"\n',
            "schedule.windows.../x",
        ),
        ('[schedule]\ntimezone = ""\n', "schedule.timezone"),
    ],
    ids=[
        "workers-shell",
        "workers-float",
        "hold-string",
        "hold-injection",
        "window-name-traversal",
        "timezone-empty",
    ],
)
def test_req256_crafted_values_rejected(tmp_path, text, key):
    path = tmp_path / "machine.toml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ScheduleError) as caught:
        load(path)
    assert str(caught.value).startswith(f"{path}: {key}:")


def _bad_directory(path):
    path.unlink()
    path.mkdir()


def _bad_empty(path):
    path.write_text("", encoding="utf-8")


def _bad_fifo(path):
    path.unlink()
    os.mkfifo(path)


def _bad_unreadable(path):
    path.write_text(EXAMPLE.replace("nice = 10", "nice = 3"), encoding="utf-8")
    path.chmod(0)


@pytest.mark.parametrize(
    "breaker",
    [
        pytest.param(_bad_directory, id="directory"),
        pytest.param(_bad_empty, id="empty-file"),
        pytest.param(
            _bad_fifo,
            id="fifo",
            marks=pytest.mark.skipif(sys.platform == "win32", reason="no FIFOs"),
        ),
        pytest.param(
            _bad_unreadable,
            id="unreadable",
            marks=pytest.mark.skipif(
                sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                reason="permissions are not enforced",
            ),
        ),
    ],
)
def test_req258_reload_survives_bad_paths(loop_schedule, breaker):
    path, lines = loop_schedule
    schedule.start()
    schedule.update(_at(20, 9))
    breaker(path)
    schedule.reload_if_changed()
    assert schedule.update(_at(20, 9)).profile == schedule.current().profile
    assert schedule.current().profile is not None
    assert schedule.current().profile.name == "office"
    failed = [line for line in lines if "schedule reload failed" in line]
    assert len(failed) == 1 and str(path) in failed[0]
    schedule.reload_if_changed()
    assert len([line for line in lines if "schedule reload failed" in line]) == 1
    if path.is_dir():
        path.rmdir()
    else:
        path.chmod(0o600)
        path.unlink()
    path.write_text(EXAMPLE.replace("nice = 10", "nice = 7"), encoding="utf-8")
    _bump_mtime(path)
    schedule.reload_if_changed()
    assert schedule.update(_at(20, 9)).nice == 7


CROSSING = """\
[schedule]
timezone = "{zone}"
default_profile = "off"

[schedule.windows.night]
days = ["fri", "sat", "sun"]
from = "22:00"
to = "06:00"
profile = "a"

[schedule.windows.day]
days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
from = "00:00"
to = "24:00"
profile = "b"

[schedule.windows.early]
days = ["sun"]
from = "01:30"
to = "03:30"
profile = "a"

[schedule.windows.late]
days = ["sat"]
from = "02:00"
to = "02:30"
profile = "b"
skip_dates = ["2026-03-29"]

[profiles.a]
hold = ["merges"]
nice = 5

[profiles.b]
gate_workers = 1

[profiles.off]
"""


@pytest.mark.parametrize(
    ("zone", "change"),
    [
        ("Europe/Berlin", date(2026, 3, 29)),
        ("Europe/Berlin", date(2026, 10, 25)),
        ("America/New_York", date(2026, 3, 8)),
        ("America/New_York", date(2026, 11, 1)),
    ],
)
def test_req257_active_never_raises(tmp_path, zone, change):
    path = tmp_path / "machine.toml"
    path.write_text(CROSSING.format(zone=zone), encoding="utf-8")
    settings = load(path)
    assert settings is not None
    start = datetime(change.year, change.month, change.day, tzinfo=UTC) - timedelta(days=4)
    for step in range(8 * 48):
        assert isinstance(active(settings, start + timedelta(minutes=30 * step)), Active)


def test_req255_working_directory_file_is_ignored(tmp_path, monkeypatch):
    work = tmp_path / "work"
    (work / "ws").mkdir(parents=True)
    for folder in (work, work / "ws"):
        (folder / "machine.toml").write_text(EXAMPLE, encoding="utf-8")
    home = tmp_path / "home"
    monkeypatch.chdir(work)
    monkeypatch.setattr(Path, "home", lambda: home)
    envs: list[dict[str, str]] = [
        {},
        {"ORCH_MACHINE_CONFIG": ""},
        {"XDG_CONFIG_HOME": ""},
        {"XDG_CONFIG_HOME": str(tmp_path / "xdg")},
        {"APPDATA": str(tmp_path / "appdata")},
    ]
    for env in envs:
        for windows in (False, True):
            if windows and "APPDATA" not in env:
                continue
            found = settings_path(env, windows=windows).resolve()
            assert found.parent.parent != work
            assert work not in found.parents
            assert found.name == "machine.toml" and found.parent.name == "orch"


def test_req255_current_is_empty_outside_run(loop_schedule):
    schedule.start()
    assert schedule.update(_at(20, 9)) != Active()
    schedule.reset()
    assert schedule.current() == Active()


def test_req258_reload_failed_line_is_printable(loop_schedule):
    path, lines = loop_schedule
    schedule.start()
    path.write_text('[schedule]\n"a\\u001b[2Jb" = 1\n', encoding="utf-8")
    schedule.reload_if_changed()
    failed = [line for line in lines if "schedule reload failed" in line]
    assert len(failed) == 1
    assert "\x1b" not in failed[0] and failed[0].isprintable()
    assert "schedule.a?[2Jb" in failed[0]
