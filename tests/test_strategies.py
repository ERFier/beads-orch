from __future__ import annotations

import dataclasses
import time
import zoneinfo
from datetime import UTC, datetime, timedelta

import pytest

from beads_orch import hooks
from beads_orch.strategies import Failure, Generic, Strategy, parse_reset


def test_generic_registered():
    assert isinstance(hooks.STRATEGIES["generic"], Generic)


def test_generic_command():
    g = Generic()
    cmd = ["agent", "-p", "{prompt}", "--x", "--p={prompt}"]
    want = ["agent", "-p", "hi", "--x", "--p=hi"]
    assert g.command(cmd, "hi", "S", False) == want
    assert g.command(cmd, "hi", "S", True) == want


def test_generic_env_and_classify():
    assert Generic().env() == {}
    msg = "You've hit your session limit · resets 4:20pm (Europe/Berlin)"
    assert Generic().classify(msg, "") is None


def test_registration_replaces(monkeypatch):
    monkeypatch.setattr(hooks, "STRATEGIES", dict(hooks.STRATEGIES))

    class Other(Strategy):
        pass

    assert hooks.strategy("generic")(Other) is Other
    assert isinstance(hooks.STRATEGIES["generic"], Other)


def test_failure_frozen():
    f = Failure("quota", "x")
    assert f.until is None
    with pytest.raises(dataclasses.FrozenInstanceError):
        f.cls = "y"


def _utc(*a):
    return datetime(*a, tzinfo=UTC)


BERLIN = zoneinfo.ZoneInfo("Europe/Berlin")


@pytest.mark.parametrize(
    ("when", "now", "want"),
    [
        (
            "4:20pm (Europe/Berlin)",
            datetime(2026, 10, 12, 15, 0, tzinfo=BERLIN),
            _utc(2026, 10, 12, 14, 20),
        ),
        (
            "4:20pm (Europe/Berlin)",
            datetime(2026, 10, 12, 17, 0, tzinfo=BERLIN),
            _utc(2026, 10, 13, 14, 20),
        ),
        ("Oct 11, 12pm (Europe/Berlin)", _utc(2026, 10, 9, 12), _utc(2026, 10, 11, 10)),
        ("12am (UTC)", _utc(2026, 10, 12, 12), _utc(2026, 10, 13, 0)),
        ("12pm (UTC)", _utc(2026, 10, 12, 8), _utc(2026, 10, 12, 12)),
        ("Jan 2, 1pm (UTC)", _utc(2026, 12, 30), _utc(2027, 1, 2, 13)),
        (
            "Oct 11, 12pm (Europe/Berlin)",
            datetime(2026, 10, 11, 14, 0, tzinfo=BERLIN),
            None,
        ),
        ("Nov 11, 1pm (UTC)", _utc(2026, 10, 12), _utc(2026, 10, 12) + timedelta(days=8)),
        ("Feb 29, 1pm (UTC)", _utc(2026, 10, 12), None),
        ("13:99pm (UTC)", _utc(2026, 10, 12), None),
        ("4:20 pm (UTC)", _utc(2026, 10, 12), None),
        ("4:20pm", _utc(2026, 10, 12), None),
        ("", _utc(2026, 10, 12), None),
        ("4:20pm (Mars/Olympus)", _utc(2026, 10, 12), None),
        ("4:20pm (Europe)", _utc(2026, 10, 12), None),
    ],
)
def test_parse_reset(when, now, want):
    assert parse_reset(when, now) == want


@pytest.mark.parametrize(
    "zone",
    [
        "../../etc/passwd",
        "/etc/localtime",
        "Europe/../../x",
        "Europe/Berlin\x00",
        ".",
        "Europe//Berlin",
    ],
)
def test_parse_reset_bad_zone_never_reaches_zoneinfo(monkeypatch, zone):
    calls = []
    monkeypatch.setattr(zoneinfo, "ZoneInfo", lambda *a: calls.append(a))
    assert parse_reset(f"4:20pm ({zone})", _utc(2026, 10, 12)) is None
    assert calls == []


def test_parse_reset_non_tzif_file(tmp_path):
    (tmp_path / "Bogus").write_text("not a tz file")
    old = zoneinfo.TZPATH
    zoneinfo.reset_tzpath([str(tmp_path)])
    zoneinfo.ZoneInfo.clear_cache()
    try:
        assert parse_reset("4:20pm (Bogus)", _utc(2026, 10, 12)) is None
    finally:
        zoneinfo.reset_tzpath(old)
        zoneinfo.ZoneInfo.clear_cache()


@pytest.mark.parametrize(
    ("when", "limit"),
    [
        ("1" * 60, 0.01),
        ("Oct " + "1" * 56, 0.01),
        ("4:20pm (" + "A/" * 26 + ")", 0.01),
        ("1" * 10**6, 1.0),
    ],
)
def test_parse_reset_long_input_fast(when, limit):
    start = time.perf_counter()
    assert parse_reset(when, _utc(2026, 10, 12)) is None
    assert time.perf_counter() - start < limit
