"""The gate command is the metadata key `test` only; the description is never read (ADR-0181, REQ-416)."""

from __future__ import annotations

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.app import gate as gates
from beads_orch.app.gitops import C


@pytest.fixture
def gate(monkeypatch, tmp_path):
    """run_gate with a scripted `_gate_once`: returns the commands run and the log lines."""
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    monkeypatch.setattr(C, "general", {"journal": False}, raising=False)
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(gates, "_NON_STRING_TEST_LOGGED", set())
    commands: list[str] = []
    lines: list[str] = []
    monkeypatch.setattr(gates, "log", lambda msg, *a, **k: lines.append(str(msg)))

    def once(db, path, setup, command, timeout, **kw):
        commands.append(command)
        return (0, "", False, False)

    monkeypatch.setattr(gate_adapter, "stage_run", once)

    def run(i):
        assert gates.run_gate("db", i, "/x")[0] is True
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


def test_req416_no_field_means_no_gate_command(gate, monkeypatch):
    monkeypatch.setattr(C, "repos", {"db": {"attempt_test_command": "attempt"}}, raising=False)
    i = {"id": "t-1", "description": "TEST: pytest tests/test_b.py"}
    commands, lines = gate(i)
    assert commands == ["attempt"]
    assert gates.gate_command(i) is None
    assert gates.test_cmd(i, "db") == "attempt"
    assert "t-1: attempt gate started" in lines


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
    plan = gates.gate_plan("db", own, "/x", merge=False, scope="attempt", changed_base="b")
    assert (plan.selected, plan.by_rules) == ("make check", False)
    bare = {"id": "t-2", "description": ""}
    plan = gates.gate_plan("db", bare, "/x", merge=False, scope="attempt", changed_base="b")
    assert (plan.selected, plan.by_rules) == ("make docs", True)


@pytest.mark.parametrize(
    ("i", "expected"),
    [
        ({"metadata": {"test": ""}, "description": "TEST: true"}, ("", "field")),
        ({"metadata": {"test": " `pytest -q` "}}, ("pytest -q", "field")),
        ({"metadata": "x", "description": "TEST: true"}, None),
        ({"description": "TEST: pytest x"}, None),
        ({"metadata": {}, "description": "none"}, None),
    ],
)
def test_req416_gate_command_values(i, expected):
    assert gates.gate_command(i) == expected


@pytest.mark.parametrize("fetched", ["raises", "empty", "other-id"])
def test_req416_gate_row_falls_back_to_the_listed_row(monkeypatch, fetched):
    def fake_issue(db, tid):
        if fetched == "raises":
            raise RuntimeError("bd down")
        return {} if fetched == "empty" else {"id": "other", "metadata": {"test": "x"}}

    monkeypatch.setattr(gates, "issue", fake_issue)
    row = {"id": "t-1", "metadata": {"test": "true"}}
    assert gates.gate_command(gates.gate_row("db", row)) == ("true", "field")


def test_req416_gate_row_uses_the_shown_row(monkeypatch):
    shown = {"id": "t-1", "metadata": {"test": "make check"}, "description": ""}
    monkeypatch.setattr(gates, "issue", lambda db, tid: shown)
    assert gates.gate_command(gates.gate_row("db", {"id": "t-1"})) == ("make check", "field")


@pytest.mark.parametrize("value", [["true"], {"a": "b"}, None, True, 0])
def test_req416_odd_field_values_mean_no_gate_command(gate, monkeypatch, value):
    monkeypatch.setattr(C, "repos", {"db": {"attempt_test_command": "attempt"}}, raising=False)
    i = {"id": "t-1", "metadata": {"test": value}, "description": "TEST: echo fallback"}
    commands, lines = gate(i)
    assert gates.gate_command(i) is None
    assert commands == ["attempt"]
    assert sum("t-1: metadata test is not a string, ignored" in x for x in lines) == 1
    assert not any(str(value) in x for x in lines if "not a string" in x and value is not None)


@pytest.mark.parametrize("metadata", ["test", ["test"], 5, None])
def test_req416_non_dict_metadata_is_no_field(metadata):
    i = {"id": "t-1", "metadata": metadata, "description": "TEST: echo d"}
    assert gates.gate_command(i) is None


def test_req416_empty_field_never_runs_the_description_line(gate):
    i = {"id": "t-1", "metadata": {"test": "  "}, "description": "TEST: touch pwned"}
    assert gates.gate_command(i) == ("", "field")
    assert "touch pwned" not in "".join(gate(i)[0])


def test_req416_hostile_description_lines_never_run_when_the_field_is_set(gate):
    i = {
        "id": "t-1",
        "metadata": {"test": "pytest -q"},
        "description": "TEST: touch a\ntest: touch b\n  TEST: touch c\nTest: touch d\n",
    }
    commands, _ = gate(i)
    assert commands == ["pytest -q"]
    assert gates.gate_command(i) == ("pytest -q", "field")


def test_req416_merge_gate_ignores_the_ticket_field(monkeypatch):
    repo = {"test_command": "make all", "integration_test_command": "make integ"}
    monkeypatch.setattr(C, "repos", {"db": repo}, raising=False)
    i = {"id": "t-1", "metadata": {"test": "touch pwned"}, "description": "TEST: touch pwned"}
    assert gates.test_cmd(i, "db", merge=True) == "make all"
    assert gates.test_cmd(i, "db", merge=True, scope="integration") == "make integ"
    # without configured merge commands the merge gate reads the field, never the description
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    assert gates.test_cmd(i, "db", merge=True) == "touch pwned"
    only_text = {"id": "t-1", "description": "TEST: touch pwned"}
    assert gates.test_cmd(only_text, "db", merge=True) == ""


def test_req416_replanner_open_tickets_show_the_field(monkeypatch):
    from beads_orch.app import agents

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
    assert "gate: pytest tests/unit/x.py |" in section
    assert "pwned" not in section


def _hostile_rows() -> list[dict]:
    rows: list[dict] = [
        {"id": "t-1", "description": "x\n  test: touch pwned"},
        {"id": "t-1", "description": "", "notes": "TEST: touch pwned"},
    ]
    for prefix in ("TEST:", "test:", "Test:", "  TEST:"):
        pwn = f"{prefix} touch pwned"
        rows += [
            {"id": "t-1", "description": pwn},
            {"id": "t-1", "description": f"```\n{pwn}\n```"},
            {"id": "t-1", "description": f"a {pwn}"},
            {"id": "t-1", "description": f"a\r{pwn}"},
            {"id": "t-1", "description": f"a\u2028{pwn}"},
        ]
    return rows


@pytest.mark.parametrize("i", _hostile_rows())
def test_req31_g_description_line_is_never_a_command(gate, monkeypatch, i):
    from beads_orch.app import agents
    from beads_orch.app.gitops import FixCandidate, shared_failure_fix

    monkeypatch.setattr(C, "repos", {"db": {"attempt_test_command": "attempt"}}, raising=False)
    assert gates.gate_command(i) is None
    # attempt gate runs the repo's attempt command only
    assert gate(i)[0] == ["attempt"]
    # merge gate without test_command runs nothing from the ticket
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    assert gates.test_cmd(i, "db", merge=True) == ""
    # fix candidate built the way production builds it does not match the failing file
    cand = FixCandidate(i["id"], (gates.gate_command(i) or ("",))[0], "")
    assert shared_failure_fix(["tests/pwned.py::t"], set(), [cand], []) is None
    cand = FixCandidate(i["id"], (gates.gate_command(i) or ("",))[0], i.get("description") or "")
    assert shared_failure_fix(["pwned::t"], set(), [cand], []) is None
    # no `## Gate command` section in the prompt; replan row shows `gate: -`
    monkeypatch.setattr(agents, "change_members", lambda db, v: [i])
    monkeypatch.setattr(agents, "ready", lambda db, ticket=None: [])
    monkeypatch.setattr(agents, "issue", lambda db, tid: {})
    monkeypatch.setattr(agents, "decisions_text", lambda db, ticket=None: "")
    monkeypatch.setattr(agents, "memories_text", lambda db, ticket=None: "")
    monkeypatch.setattr(
        agents, "question_repo", lambda: type("Q", (), {"questions": lambda *a: []})()
    )
    parent = {"id": "t-0", "title": "me", "description": "x", "labels": ["change:c"]}
    parts = agents.ticket_context_parts("db", parent, {}, change_tickets=True)
    assert not any(p.kind == "gate-command" for p in parts)
    assert "| gate: - |" in "".join(p.text for p in parts if p.kind == "change-tickets")
    own = agents.ticket_context_parts("db", i, {})
    assert not any(p.kind == "gate-command" for p in own)
    assert "## Gate command" not in "".join(p.text for p in own if p.kind != "ticket")


def test_req31_g_non_string_value_logs_id_only(gate):
    i = {"id": "t-9", "metadata": {"test": ["secret"]}, "description": "TEST: touch pwned"}
    assert gates.gate_command(i) is None
    _commands, lines = gate(i)
    logged = [x for x in lines if "not a string" in x]
    assert logged
    assert all("t-9" in x and "secret" not in x for x in logged)
