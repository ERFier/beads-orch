"""The gate command field takes precedence over the description (ADR-0082, REQ-416)."""

from __future__ import annotations

import pytest

from beads_orch import gitops
from beads_orch.adapters import gate as gate_adapter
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

    monkeypatch.setattr(gate_adapter, "stage_run", once)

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
    monkeypatch.setattr(gate_adapter, "changed_paths", lambda path, base: ("docs/a.md",))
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


@pytest.mark.parametrize("value", [["true"], {"a": "b"}, None, True, 0])
def test_req416_odd_field_values_use_the_description_fallback(gate, value):
    i = {"id": "t-1", "metadata": {"test": value}, "description": "TEST: echo fallback"}
    commands, lines = gate(i)
    assert commands == ["echo fallback"]
    assert sum("t-1: metadata test is not a string, ignored" in x for x in lines) == 1


@pytest.mark.parametrize("metadata", ["test", ["test"], 5, None])
def test_req416_non_dict_metadata_is_no_field(metadata):
    i = {"id": "t-1", "metadata": metadata, "description": "TEST: echo d"}
    assert gitops.gate_command(i) == ("echo d", "description")


def test_req416_empty_field_never_runs_the_description_line(gate):
    i = {"id": "t-1", "metadata": {"test": "  "}, "description": "TEST: touch pwned"}
    assert gitops.gate_command(i) == ("", "field")
    assert "touch pwned" not in "".join(gate(i)[0])


def test_req416_hostile_description_lines_never_run_when_the_field_is_set(gate):
    i = {
        "id": "t-1",
        "metadata": {"test": "pytest -q"},
        "description": "TEST: touch a\ntest: touch b\n  TEST: touch c\nTest: touch d\n",
    }
    commands, _ = gate(i)
    assert commands == ["pytest -q"]
    assert gitops.test_line(i) == "pytest -q"


def test_req416_merge_gate_ignores_the_ticket_field(monkeypatch):
    repo = {"test_command": "make all", "integration_test_command": "make integ"}
    monkeypatch.setattr(C, "repos", {"db": repo}, raising=False)
    i = {"id": "t-1", "metadata": {"test": "touch pwned"}, "description": "TEST: touch pwned"}
    assert gitops.test_cmd(i, "db", merge=True) == "make all"
    assert gitops.test_cmd(i, "db", merge=True, scope="integration") == "make integ"
    # without configured merge commands the merge gate still reads the ticket
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    assert gitops.test_cmd(i, "db", merge=True) == "touch pwned"


def test_req416_replanner_open_tickets_show_the_field(monkeypatch):
    from beads_orch import agents

    row = {
        "id": "t-2",
        "title": "other",
        "metadata": {"test": "pytest tests/unit/x.py"},
        "description": "TEST: touch pwned\ntest: touch pwned2\n",
    }
    monkeypatch.setattr(agents, "change_members", lambda db, v: [row])
    monkeypatch.setattr(agents, "ready", lambda db: [])
    section = agents._change_tickets_section("db", {"id": "t-1", "labels": ["change:c1"]})
    assert section is not None
    assert "TEST: pytest tests/unit/x.py |" in section
    assert "pwned" not in section
