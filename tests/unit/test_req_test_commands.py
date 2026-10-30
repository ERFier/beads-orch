"""test_command_entries checks each entry of a result's test_commands (ADR-0082, REQ-418)."""

from __future__ import annotations

import pytest

from beads_orch import kinds

OK = {"e.1"}


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("other-7", "pytest"),
        ("e.1", "   "),
        ("e.1", "x" * 2001),
        ("e.1", "pytest\nrm -rf ~"),
        ("e.1", "pytest\rx"),
        ("e.1", "pytest\tx"),
        ("e.1", "pytest\x00x"),
        ("e.1", "pytest\x7fx"),
        ("e.1", 5),
    ],
    ids=["foreign", "empty", "too-long", "lf", "cr", "tab", "nul", "del", "non-string"],
)
def test_req418_invalid_entry_is_skipped(key, value):
    write, skipped = kinds.test_command_entries({key: value}, OK)
    assert write == {}
    assert [x for x, _ in skipped] == [key]
    assert str(value) not in " ".join(r for _, r in skipped)


def test_req418_non_object_field():
    write, skipped = kinds.test_command_entries(["e.1"], OK)
    assert write == {} and len(skipped) == 1


def test_req418_valid_entry_is_stripped():
    write, skipped = kinds.test_command_entries({"e.1": " `pytest -q` "}, OK)
    assert write == {"e.1": "pytest -q"} and skipped == []
    assert kinds.test_command_entries({"e.1": "x" * 2000}, OK)[0] == {"e.1": "x" * 2000}
