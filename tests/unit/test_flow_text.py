from __future__ import annotations

from datetime import UTC, datetime

import pytest

from beads_orch.core import dispatch
from beads_orch.core.text import one_line

NOW = datetime(2026, 10, 17, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize("name", ["flow-order", "a", "A1.b_c-d", "a" * 100])
def test_change_name_accepts(name):
    assert dispatch.check_change_name(name) == name


@pytest.mark.parametrize(
    "name",
    ["", "a/b", "a\\b", "..", "x..y", "-x", ".x", "archive", "/etc", "a b", "x\n", "a" * 101, None],
)
def test_change_name_rejects(name):
    with pytest.raises(ValueError, match="^invalid change name:"):
        dispatch.check_change_name(name)


def test_one_line_cases():
    assert one_line("a\x1b[2Jb\nsecond") == "a?[2Jb"
    out = one_line("\x1b]52;c;cm0gLXJm\x07x")
    assert "\x1b" not in out and "\x07" not in out
    assert one_line("x y") == "x"
    assert one_line("x\ry") == "x"
    assert one_line("‮evil").startswith("?")
    assert one_line("a​b") == "a?b"
    assert len(one_line("a" * 200)) == 80
    assert one_line("abcdefgh", n=5) == "abcde"
    assert one_line(None) == ""
    assert one_line("") == ""


def test_age_text():
    assert dispatch.age_text("2026-10-17T11:55:00+00:00", NOW) == "5m"
    assert dispatch.age_text("2026-10-17T10:55:00Z", NOW) == "1h05m"
    assert dispatch.age_text("2026-10-15T08:00:00", NOW) == "2d4h"
    assert dispatch.age_text("2026-10-17T11:55:00Z", NOW) == "5m"
    for bad in (None, "", "garbage"):
        assert dispatch.age_text(bad, NOW) == "?"
    assert dispatch.age_text("2026-10-17T13:00:00Z", NOW) == "0m"
