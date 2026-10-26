"""Machine settings location and checked schedule data (no processes)."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from beads_orch.schedule import Profile, ScheduleError, Settings, Window, load, settings_path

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
        (EXAMPLE.replace("hold =", "max_parallel = 2\nhold ="), "profiles.office.max_parallel", ""),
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
        "max-parallel",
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


def test_req256_key_with_escape_is_printable(tmp_path):
    path = tmp_path / "machine.toml"
    path.write_text('[schedule]\n"a\\u001b[2Jb" = 1', encoding="utf-8")
    with pytest.raises(ScheduleError) as caught:
        load(path)
    message = str(caught.value)
    assert message.startswith(f"{path}: schedule.a?[2Jb:")
    assert message.isprintable()
    assert "\x1b" not in message
