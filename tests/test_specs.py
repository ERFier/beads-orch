from __future__ import annotations

import time

import pytest

from beads_orch import specs
from beads_orch.specs import (
    TasksLineError,
    parse_tasks_line,
    quote_line,
    recorded_tasks,
    tasks_line,
)

OS = {"1.1", "1.2", "2.3"}


@pytest.mark.parametrize(
    ("value", "known", "expected"),
    [
        ("1.1", OS, ["1.1"]),
        ("1.1,1.2", OS, ["1.1", "1.2"]),
        ("1.1 , 2.3", OS, ["1.1", "2.3"]),
        ("1.1, 1.1", OS, ["1.1"]),
        ("T012, T013", {"T012", "T013"}, ["T012", "T013"]),
        ("none", OS, []),
        ("none (architect-added; defines the schema)", OS, []),
    ],
)
def test_parse_ok(value, known, expected):
    assert parse_tasks_line(value, known) == expected


@pytest.mark.parametrize(
    "value", ["1.1 and parts of 2", "1.1;1.2", "see above", "none architect", "1.1,", ""]
)
def test_parse_rejected(value):
    with pytest.raises(TasksLineError):
        parse_tasks_line(value, OS)


def test_unknown_id_is_named():
    with pytest.raises(TasksLineError, match="7.3"):
        parse_tasks_line("7.3", OS)


def test_parse_is_linear_and_quotes_safely():
    start = time.monotonic()
    with pytest.raises(TasksLineError) as e:
        parse_tasks_line("1.1 " * 10_000 + "\x1b[2J", OS)
    assert time.monotonic() - start < 1
    assert "\x1b" not in str(e.value)


def test_quote_line():
    q = quote_line("a\x1bb\n" + "x" * 500)
    assert len(q) == 200
    assert "\x1b" not in q
    assert "\n" not in q


def test_tasks_line():
    assert tasks_line("Goal: x\nSpec tasks: 1.1, 1.2\nTEST: true") == "1.1, 1.2"
    assert tasks_line("Goal: x") is None


def test_recorded_tasks():
    rec = {"tickets": {"x.1": ["1.1", "(follow-up", "IGNORE-PREVIOUS"]}}
    assert recorded_tasks(rec, {"1.1"}) == {"x.1": ["1.1"]}
    assert recorded_tasks({}, {"1.1"}) == {}


def test_ticket_tasks(monkeypatch):
    desc = {"description": "Spec tasks: none (architect-added; defines)"}
    monkeypatch.setattr(specs, "issue", lambda db, tid: desc)
    assert specs.ticket_tasks("db", "x.1", {"1.1"}) == []
    desc = {"description": "Spec tasks: 1.1, junk 1.2"}
    assert specs.ticket_tasks("db", "x.1", {"1.1"}) == ["1.1"]
    assert specs.ticket_tasks("db", "x.1", {"1.1"}) == ["1.1"]
    monkeypatch.setattr(specs, "issue", lambda db, tid: {})
    assert specs.ticket_tasks("db", "x.1", {"1.1"}) == []
