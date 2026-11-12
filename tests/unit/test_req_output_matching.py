"""Security test cases REQ-65..REQ-69 (unit level) for ClaudeCode.classify, sanitise, parse_reset."""

from __future__ import annotations

import zoneinfo
from datetime import UTC, datetime, timedelta

import pytest

from beads_orch.adapters import strategies
from beads_orch.adapters.strategies import ClaudeCode, Generic, parse_reset, sanitise
from tests.linearity import assert_linear, assert_not_slower

SESSION = "You've hit your session limit · resets 4:20pm (Europe/Berlin)"
WEEKLY = "You've hit your weekly limit · resets Oct 11, 12pm (Europe/Berlin)"
REFUSED = "API Error: Unable to connect to API (ConnectionRefused)"
SOCKET = (
    "API Error: The socket connection was closed unexpectedly. "
    "For more information, pass `verbose: true` in the second argument to fetch()"
)
LITERALS = [(SESSION, "quota"), (WEEKLY, "quota"), (REFUSED, "network"), (SOCKET, "network")]
NOW = datetime(2026, 10, 9, 8, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    monkeypatch.setattr(strategies, "now_utc", lambda: NOW)


def _linear(make):
    cc = ClaudeCode()
    return assert_linear(lambda out: cc.classify(out, ""), make, 10**3, 10**5)


# REQ-65


@pytest.mark.parametrize(("lit", "cls"), LITERALS)
def test_req65_a_sole_line_matches(lit, cls):
    cc = ClaudeCode()
    for out in (lit, lit + "\n", lit + "\r\n", "\n  \n" + lit + "\r\n\n \t\n"):
        f = cc.classify(out, "")
        assert f is not None
        assert f.cls == cls
        assert f.detail == lit


@pytest.mark.parametrize(("lit", "cls"), LITERALS)
def test_req65_b_not_sole_line_is_none(lit, cls):
    cc = ClaudeCode()
    assert cc.classify("working...\n" + lit, "") is None
    assert cc.classify(lit + "\ndone", "") is None
    assert cc.classify("a\n" + lit + "\nb\n", "") is None


@pytest.mark.parametrize(("lit", "cls"), LITERALS)
def test_req65_c_stderr_ignored_and_generic_never(lit, cls):
    assert ClaudeCode().classify("", lit) is None
    assert ClaudeCode().classify("\n", lit + "\n") is None
    assert Generic().classify(lit, "") is None
    assert Generic().classify("", lit) is None


# REQ-66


def test_req66_a_huge_when_is_none():
    assert _linear(lambda n: "You've hit your session limit · resets " + "a" * n) is None


def test_req66_b_huge_network_tail_is_none():
    out = lambda n: "API Error: The socket connection was closed unexpectedly." + "a" * n  # noqa: E731
    assert _linear(out) is None


def test_req66_c_many_lines_is_none():
    assert _linear(lambda n: (SESSION + "\n") * n) is None


def test_req66_d_many_blank_lines_then_literal():
    f = _linear(lambda n: "\n" * n + SESSION)
    assert f is not None
    assert f.cls == "quota"


@pytest.mark.parametrize(
    "when",
    ["1" * 60, "Oct " + "1" * 56, "4:20pm (" + "A/" * 26 + ")"],
    ids=["digits", "oct", "zone"],
)
def test_req66_e_parse_reset_crafted_when(when):
    out = assert_not_slower(
        lambda: parse_reset(when, NOW), lambda: parse_reset("4:20pm (Europe/Berlin)", NOW)
    )
    assert out is None


# REQ-67


def test_req67_a_detail_sanitised_and_capped():
    tail = "\t\x1b[2J\u202e\u2028\u2029\x85"
    line = "API Error: The socket connection was closed unexpectedly. \u00b7 " + tail + "z" * 100
    f = ClaudeCode().classify(line, "")
    assert f is not None
    assert len(f.detail) <= 300
    assert f.detail.isprintable()
    assert "\u00b7" in f.detail
    assert "\x1b" not in f.detail
    assert "\u202e" not in f.detail
    # sanitise itself on a 5000-character line whose tail holds the control characters
    long = "a" * 280 + "\u00b7" + tail + "b" * 4700
    d = sanitise(long)
    assert len(d) == 300
    assert d.isprintable()
    assert d[281:] == "  [2J    " + "b" * (300 - 281 - 9)
    assert d.startswith("a" * 280 + "\u00b7 ")


# REQ-68


class Spy:
    def __init__(self):
        self.calls = []

    def __call__(self, key):
        self.calls.append(key)
        raise AssertionError("ZoneInfo must not be called")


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
def test_req68_a_bad_zone_never_reaches_zoneinfo(monkeypatch, zone):
    spy = Spy()
    monkeypatch.setattr(zoneinfo, "ZoneInfo", spy)
    assert parse_reset(f"4:20pm ({zone})", NOW) is None
    assert spy.calls == []


@pytest.mark.parametrize("zone", ["Europe", "Mars/Olympus"])
def test_req68_a_directory_and_unknown_zone_are_none(zone):
    assert parse_reset(f"4:20pm ({zone})", NOW) is None


def test_req68_b_non_tzif_file_is_none(tmp_path):
    (tmp_path / "Bogus").write_bytes(b"this is not a tz database file\n" * 4)
    old = zoneinfo.TZPATH
    zoneinfo.reset_tzpath([str(tmp_path)])
    try:
        zoneinfo.ZoneInfo.clear_cache()
        assert parse_reset("4:20pm (Bogus)", NOW) is None
    finally:
        zoneinfo.reset_tzpath(list(old))
        zoneinfo.ZoneInfo.clear_cache()


# REQ-69


def test_req69_a_next_occurrence_and_dated_form():
    now = datetime(2026, 10, 9, 15, 0, tzinfo=UTC)  # 17:00 Berlin (CEST)
    assert parse_reset("4:20pm (Europe/Berlin)", now) == datetime(2026, 10, 10, 14, 20, tzinfo=UTC)
    assert parse_reset("Oct 11, 12pm (Europe/Berlin)", now) == datetime(
        2026, 10, 11, 10, 0, tzinfo=UTC
    )


def test_req69_b_cap_and_unreadable():
    far = parse_reset("Nov 8, 12pm (UTC)", NOW)
    assert far == NOW + timedelta(days=8)
    # Feb 29 in a non-leap year (2026) and an invalid time
    assert parse_reset("Feb 29, 1pm (UTC)", NOW) is None
    assert parse_reset("13:99pm (UTC)", NOW) is None
    f = ClaudeCode().classify("You've hit your weekly limit · resets Feb 29, 1pm (UTC)", "")
    assert f is not None
    assert f.until is None


def test_req69_b_result_always_in_window():
    for when in ["1am (UTC)", "11:59pm (UTC)", "Oct 9, 8am (UTC)", "Dec 31, 11pm (UTC)"]:
        r = parse_reset(when, NOW)
        assert r is None or NOW < r <= NOW + timedelta(days=8)
