"""test_command_entries checks each entry of a result's test_commands (ADR-0082, REQ-418)."""

from __future__ import annotations

import pytest

from beads_orch.app.kinds import plan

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
    write, skipped = plan.test_command_entries({key: value}, OK)
    assert write == {}
    assert [x for x, _ in skipped] == [key]
    assert str(value) not in " ".join(r for _, r in skipped)


def test_req418_valid_entry_is_stripped():
    write, skipped = plan.test_command_entries({"e.1": " `pytest -q` "}, OK)
    assert write == {"e.1": "pytest -q"} and skipped == []
    assert plan.test_command_entries({"e.1": "x" * 2000}, OK)[0] == {"e.1": "x" * 2000}


@pytest.mark.parametrize("value", ["--unset-metadata x", "-", "$(touch pwned)", "a=b 'c' `d` é✓"])
def test_req418_awkward_values_pass_through_verbatim(value):
    assert plan.test_command_entries({"e.1": value}, OK) == ({"e.1": value}, [])


@pytest.mark.parametrize("value", ["  ", "`", "``", " ` ` "])
def test_req418_blank_after_stripping_is_rejected(value):
    write, skipped = plan.test_command_entries({"e.1": value}, OK)
    assert write == {} and len(skipped) == 1


def test_req418_length_boundary_counts_characters():
    assert plan.test_command_entries({"e.1": "é" * 2000}, OK)[0] == {"e.1": "é" * 2000}
    assert plan.test_command_entries({"e.1": "é" * 2001}, OK)[0] == {}


@pytest.mark.parametrize("field", ["pytest", ["e.1"], 5, None, True], ids=repr)
def test_req418_non_object_field_types(field):
    assert plan.test_command_entries(field, OK) == ({}, [("", "not an object")])


@pytest.mark.parametrize("key", ["-x", "--unset-metadata", "e.1 ", "e.2"])
def test_req418_keys_outside_the_accepted_set_are_skipped(key):
    write, skipped = plan.test_command_entries({key: "pytest"}, OK)
    assert write == {} and [k for k, _ in skipped] == [key]


def test_req418_raising_writer_never_propagates(monkeypatch):
    logs: list[str] = []

    def boom(*a):
        raise RuntimeError("boom\nsecret")

    monkeypatch.setattr("beads_orch.app.kinds.plan.write_gate_command", boom)
    monkeypatch.setattr("beads_orch.app.kinds.common.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.work.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.review.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.plan.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.answer.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.rank.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.summary.log", logs.append)
    plan._write_test_commands("db", "t-1", {"test_commands": {"e.1": "pytest"}}, OK)
    assert logs == ["t-1: test_commands not processed: boom"]
