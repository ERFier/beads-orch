from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from beads_orch.platform import journal
from beads_orch.platform.util import parse_time, utc_z

T = datetime(2026, 11, 1, 10, 0, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "value",
    [
        "2026-11-01T10:00:00Z",
        "2026-11-01T10:00:00+00:00",
        " 2026-11-01T10:00:00+00:00 \n",
        "2026-11-01T10:00:00",
    ],
)
def test_parse_time_accepts_stored_forms(value: str) -> None:
    assert parse_time(value) == T


@pytest.mark.parametrize("value", ["", "x", None, 5])
def test_parse_time_rejects_other_values(value: object) -> None:
    assert parse_time(value) is None


def test_old_journal_and_z_forms_are_the_same_instant() -> None:
    assert parse_time(journal.iso(T)) == parse_time(utc_z(T))


def test_utc_z_converts_to_utc() -> None:
    t = datetime(2026, 11, 1, 12, 0, 0, tzinfo=timezone(timedelta(hours=2)))
    assert utc_z(t) == "2026-11-01T10:00:00Z"


def test_utc_z_now_parses_back() -> None:
    s = utc_z()
    assert s.endswith("Z")
    assert parse_time(s) is not None
