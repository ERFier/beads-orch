"""The gate command field takes precedence over the description (ADR-0082, REQ-416)."""

from __future__ import annotations

import pytest

from beads_orch import gitops
from beads_orch.gitops import C


@pytest.fixture
def gate(monkeypatch, tmp_path):
    """run_gate with a scripted `_gate_once`: returns the commands run and the log lines."""
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    monkeypatch.setattr(C, "general", {"journal": False}, raising=False)
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(gitops, "_NON_STRING_TEST_LOGGED", set())
    commands: list[str] = []
    lines: list[str] = []
    monkeypatch.setattr(gitops, "log", lambda msg, *a, **k: lines.append(str(msg)))

    def once(db, path, setup, command, timeout, **kw):
        commands.append(command)
        return (0, "", False, False)

    monkeypatch.setattr(gitops, "_gate_once", once)

    def run(i):
        assert gitops.run_gate("db", i, "/x")[0] is True
        return commands, lines

    return run


def test_req416_field_wins_over_quoted_line(gate):
    i = {
        "id": "t-1",
        "metadata": {"test": "pytest tests/unit/test_a.py"},
        "description": "TEST: <tests to run, e.g. don't>",
    }
    commands, lines = gate(i)
    assert commands == ["pytest tests/unit/test_a.py"]
    assert "t-1: attempt gate started (gate command from field)" in lines


def test_req416_no_field(gate):
    i = {"id": "t-1", "description": "TEST: pytest tests/test_b.py"}
    commands, lines = gate(i)
    assert commands == ["pytest tests/test_b.py"]
    assert gitops.gate_command(i) == ("pytest tests/test_b.py", "description")
    assert "t-1: attempt gate started" in lines


def test_req416_non_string_field(gate):
    i = {"id": "t-1", "metadata": {"test": 1}, "description": "TEST: true"}
    commands, lines = gate(i)
    assert commands == ["true"]
    assert gitops.gate_command(i) == ("true", "description")
    assert sum("t-1: metadata test is not a string, ignored" in x for x in lines) == 1


def test_req416_field_wins_over_test_line(gate):
    i = {
        "id": "t-1",
        "metadata": {"test": "pytest tests/unit/test_b.py"},
        "description": "TEST: pytest tests/test_a.py",
    }
    assert gate(i)[0] == ["pytest tests/unit/test_b.py"]


def test_req416_gate_rules_see_the_field(monkeypatch):
    rules = [{"name": "docs", "paths": ["docs/**"], "command": "make docs"}]
    monkeypatch.setattr(C, "repos", {"db": {"gate_rules": rules}}, raising=False)
    monkeypatch.setattr(gitops, "changed_paths", lambda path, base: ("docs/a.md",))
    own = {"id": "t-1", "metadata": {"test": "make check"}, "description": ""}
    plan = gitops.gate_plan("db", own, "/x", merge=False, scope="attempt", changed_base="b")
    assert (plan.selected, plan.by_rules) == ("make check", False)
    bare = {"id": "t-2", "description": ""}
    plan = gitops.gate_plan("db", bare, "/x", merge=False, scope="attempt", changed_base="b")
    assert (plan.selected, plan.by_rules) == ("make docs", True)


@pytest.mark.parametrize(
    ("i", "expected"),
    [
        ({"metadata": {"test": ""}, "description": "TEST: true"}, ("", "field")),
        ({"metadata": {"test": " `pytest -q` "}}, ("pytest -q", "field")),
        ({"metadata": "x", "description": "TEST: true"}, ("true", "description")),
        ({"metadata": {}, "description": "none"}, None),
    ],
)
def test_req416_gate_command_values(i, expected):
    assert gitops.gate_command(i) == expected
    assert gitops.test_line(i) == (expected[0] if expected else "")


@pytest.mark.parametrize("fetched", ["raises", "empty", "other-id"])
def test_req416_gate_row_falls_back_to_the_listed_row(monkeypatch, fetched):
    def fake_issue(db, tid):
        if fetched == "raises":
            raise RuntimeError("bd down")
        return {} if fetched == "empty" else {"id": "other", "metadata": {"test": "x"}}

    monkeypatch.setattr(gitops, "issue", fake_issue)
    row = {"id": "t-1", "description": "TEST: true"}
    assert gitops.test_line(gitops.gate_row("db", row)) == "true"


def test_req416_gate_row_uses_the_shown_row(monkeypatch):
    shown = {"id": "t-1", "metadata": {"test": "make check"}, "description": ""}
    monkeypatch.setattr(gitops, "issue", lambda db, tid: shown)
    assert gitops.gate_command(gitops.gate_row("db", {"id": "t-1"})) == ("make check", "field")
