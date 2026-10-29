"""Named host settings and TOML conversion errors."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path

import pytest

from beads_orch import schedule
from beads_orch.schedule import Active, ScheduleError, active, describe, host_info, load

MACHINE_ID = "0123456789abcdef0123456789abcdef"
UPPER_ID = "ABCDEF0123456789ABCDEF0123456789"


def _hash(value: str) -> str:
    return hashlib.sha256(b"beads-orch host\0" + value.encode()).hexdigest()[:12]


@pytest.fixture(autouse=True)
def host_env(tmp_path, monkeypatch):
    """Point every host source into tmp_path; nothing exists until a test writes it."""
    schedule.reset()
    monkeypatch.setattr(
        schedule, "MACHINE_ID_FILES", (tmp_path / "machine-id", tmp_path / "dbus-machine-id")
    )
    monkeypatch.setattr(schedule, "CPUINFO_PATH", tmp_path / "cpuinfo")
    monkeypatch.setattr(schedule, "MEMINFO_PATH", tmp_path / "meminfo")
    monkeypatch.setattr(schedule.socket, "gethostname", lambda: "")
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(tmp_path / "machine.toml"))
    yield tmp_path
    schedule.reset()


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_req337_host_table(tmp_path: Path) -> None:
    named = load(_write(tmp_path / "named.toml", '[host]\nname = "xeon-vm"\n'))
    assert named is not None
    assert named.host_name == "xeon-vm"

    only_host = load(_write(tmp_path / "host.toml", '[host]\nname = "xeon-vm"\n'))
    assert only_host is not None
    assert only_host.windows == ()
    assert only_host.profiles == {}
    result = active(only_host, datetime(2026, 10, 20, 9, tzinfo=UTC))
    assert (result.window, result.profile) == (None, None)


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ('[host]\nname = "unknown"\n', "host.name"),
        ('[host]\nname = "a b"\n', "host.name"),
        ('[host]\nid = "x"\n', "host.id"),
        ("[host]\nname = 5\n", "host.name"),
    ],
)
def test_req337_host_table_invalid(tmp_path: Path, text: str, key: str) -> None:
    path = _write(tmp_path / "invalid.toml", text)
    with pytest.raises(ScheduleError) as info:
        load(path)
    assert str(path) in str(info.value)
    assert key in str(info.value)


def test_req337_oversized_integer_settings(tmp_path: Path) -> None:
    path = _write(tmp_path / "oversized.toml", "[host]\nname = " + "9" * 5000)
    with pytest.raises(ScheduleError) as info:
        load(path)
    assert str(path) in str(info.value)
    assert "file" in str(info.value)


@pytest.mark.parametrize(
    ("case", "expected_source", "expected_raw"),
    [
        ("named", "named", None),
        ("etc", "machine-id", MACHINE_ID),
        ("dbus", "machine-id", MACHINE_ID),
        ("upper", "machine-id", UPPER_ID),
        ("unencodable", "none", None),
        ("malformed", "hostname", None),
        ("hostname", "hostname", "96897809c8ff"),
        ("empty", "none", None),
    ],
)
def test_req334_host_id(host_env, monkeypatch, case, expected_source, expected_raw):
    if case == "named":
        _write(host_env / "machine.toml", '[host]\nname = "xeon-vm"\n')
    if case == "etc":
        _write(host_env / "machine-id", MACHINE_ID + "\n")
    if case == "dbus":
        _write(host_env / "dbus-machine-id", MACHINE_ID + "\n")
    if case == "upper":
        _write(host_env / "machine-id", UPPER_ID + "\n")
    if case == "unencodable":
        monkeypatch.setattr(schedule.socket, "gethostname", lambda: "host-\udcff")
    if case == "malformed":
        _write(host_env / "machine-id", "not-a-machine-id\n")
    if case in ("hostname", "malformed"):
        monkeypatch.setattr(schedule.socket, "gethostname", lambda: "96897809c8ff")
        expected_raw = "96897809c8ff"
    info = host_info()
    assert info.source == expected_source
    if case == "upper":
        assert info.host == "05f3355a1770"
    if case == "unencodable":
        assert describe(None, Active(), path=host_env / "machine.toml")[-1] == "host unknown"
    if case == "named":
        assert info.host == "xeon-vm"
    elif case in ("empty", "unencodable"):
        assert info.host is None
    else:
        assert expected_raw is not None
        assert info.host == _hash(expected_raw)
        assert len(info.host) == 12
        assert expected_raw not in repr(info)


def test_req334_hardware_readings(host_env):
    assert (host_info().cpu_model, host_info().mem_mb) == (None, None)
    schedule.reset()
    _write(
        host_env / "cpuinfo",
        "processor\t: 0\nmodel name\t: Xeon\x1b[31m\x0bA\x0c "
        + "x" * 300
        + "\nmodel name\t: other\n",
    )
    _write(host_env / "meminfo", "MemFree: 1 kB\nMemTotal:       24615700 kB\n")
    info = host_info()
    assert info.cpu_model is not None
    assert info.cpu_model.startswith("Xeon[31mA x")
    assert len(info.cpu_model) == 100
    assert info.cpu_model.isprintable()
    assert info.mem_mb == 24039


def test_req334_hardware_readings_degrade(host_env, monkeypatch):
    _write(host_env / "cpuinfo", "model name\t: Xeon\n")
    _write(host_env / "meminfo", "MemTotal: " + "9" * 400 + " kB\n")
    assert host_info().mem_mb is None
    schedule.reset()
    _write(host_env / "meminfo", "MemTotal:       24615700 kB\n")
    monkeypatch.setattr(schedule.sys, "platform", "darwin")
    info = host_info()
    assert (info.cpu_model, info.mem_mb) == (None, None)


def test_req337_describe(host_env, monkeypatch):
    monkeypatch.setattr(schedule.socket, "gethostname", lambda: "96897809c8ff")
    path = host_env / "machine.toml"
    lines = describe(None, Active(), path=path)
    assert lines[-1] == f"host {_hash('96897809c8ff')} (from hostname)"
    assert "96897809c8ff" not in lines[-1]
    settings = load(_write(path, '[host]\nname = "xeon-vm"\n'))
    assert describe(settings, active(settings, datetime(2026, 10, 20, tzinfo=UTC)), path=path)[
        -1
    ] == ("host xeon-vm (named)")
    schedule.reset()
    monkeypatch.setattr(schedule.socket, "gethostname", lambda: "")
    assert describe(None, Active(), path=path, error="bad")[-1] == "host unknown"


def test_usable_cpus_is_positive_or_none():
    count = schedule.usable_cpus()
    assert count is None or count >= 1


def test_req334_host_readings_cached_name_not(host_env, monkeypatch):
    monkeypatch.setattr(schedule.socket, "gethostname", lambda: "host-a")
    first = host_info()
    monkeypatch.setattr(schedule.socket, "gethostname", lambda: "host-b")
    assert host_info() == first
    path = _write(host_env / "machine.toml", '[host]\nname = "one"\n')
    assert host_info().host == "one"
    _write(path, '[host]\nname = "two"\n')
    assert host_info().host == "two"
    path.unlink()
    assert host_info() == first
    schedule.reset()
    assert host_info().host == _hash("host-b")


def test_req334_host_info_oversized_integer_settings(host_env, monkeypatch):
    monkeypatch.setattr(schedule.socket, "gethostname", lambda: "96897809c8ff")
    path = _write(host_env / "machine.toml", "[host]\nname = " + "9" * 5000)
    assert (host_info().host, host_info().source) == (_hash("96897809c8ff"), "hostname")
    lines = describe(None, Active(), path=path, error="bad")
    assert lines[-1] == f"host {_hash('96897809c8ff')} (from hostname)"
