"""The tool selection rule (ADR-0016 Decision 1): choose_tool, pick_tool and the processors' None path.

REQ-85, REQ-86, REQ-93: the rule never returns a name that is not listed and never raises.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from beads_orch import kinds
from beads_orch.config import C
from beads_orch.kinds import choose_tool, paused_providers, pick_tool

TOOLS = {
    "a": {"cmd": ["x"], "provider": "pa"},
    "b": {"cmd": ["x"], "provider": "pb"},
    "c": {"cmd": ["x"], "provider": "pc"},
}


@pytest.fixture(autouse=True)
def _tools(monkeypatch):
    monkeypatch.setattr(C, "tools", TOOLS, raising=False)
    monkeypatch.setattr(kinds, "provider_of", lambda name: TOOLS[name]["provider"])


@pytest.mark.parametrize(
    ("tools", "paused", "last", "expected"),
    [
        (["a", "b", "c"], set(), "c", "c"),  # the last tool is listed and free
        (["a", "b", "c"], {"pc"}, "c", "a"),  # its provider is paused: first free
        (["a", "b", "c"], {"pc", "pa"}, "c", "b"),
        (["a", "b"], set(), "gone", "a"),  # a removed tool: no KeyError
        (["a", "b"], set(), "c", "a"),  # defined but not listed
        (["a", "b"], set(), None, "a"),
        (["a", "b"], {"pa"}, None, "b"),
        (["a", "b"], {"pa", "pb"}, None, None),  # every provider paused
        (["a", "b"], {"pa", "pb"}, "a", None),
        (["undefined", "a"], {"pa"}, None, "undefined"),  # unknown name counts as not paused
        (["a", "undefined"], {"pa"}, "undefined", "undefined"),
        ([], set(), None, None),
    ],
)
def test_choose_tool(tools, paused, last, expected):
    assert choose_tool(tools, frozenset(paused), last) == expected


def _later(hours=1):
    return (datetime.now(UTC) + timedelta(hours=hours)).isoformat()


def _paused(*names):
    return {n: {"until": _later(), "cls": "quota", "step": 0, "expired": False} for n in names}


def test_paused_providers_lists_only_active_entries():
    s = {
        "paused": {
            **_paused("pa"),
            "pb": {"until": _later(-1), "expired": False},
            "pc": {"until": _later(), "expired": True},
        }
    }
    assert paused_providers(s) == frozenset({"pa"})
    assert paused_providers({}) == frozenset()


@pytest.mark.parametrize(
    "ticket",
    [
        None,
        "nope",
        {"session": "x"},
        {"session": {"tool": 7}},
        {"session": {"tool": None}},
        {"session": {}},
    ],
)
def test_pick_tool_ignores_a_bad_session(ticket):
    s = {"tickets": {} if ticket is None else {"db:t1": ticket}}
    before = repr(s)
    assert pick_tool(s, "db", "t1", {"tools": ["a", "b"]}) == "a"
    assert repr(s) == before
    assert "db:t1" not in s["tickets"] or s["tickets"]["db:t1"] == ticket


def test_pick_tool_without_tickets_section_and_with_a_session():
    assert pick_tool({}, "db", "t1", {"tools": ["a"]}) == "a"
    s = {"tickets": {"db:t1": {"session": {"tool": "b", "id": None}}}}
    assert pick_tool(s, "db", "t1", {"tools": ["a", "b"]}) == "b"
    s["paused"] = _paused("pb")
    assert pick_tool(s, "db", "t1", {"tools": ["a", "b"]}) == "a"
    assert pick_tool(s, "db", "t1", {"tool": "b"}) is None  # a single tool still works
    assert pick_tool(s, "db", "t2", {}) is None  # agentless role: nothing to pick


def test_note_run_stores_the_tool_even_without_a_session_id():
    st = {"history": []}
    kinds.note_run(st, {"tool": "a"})
    assert st["session"] == {"tool": "a", "id": None}
    kinds.note_run(st, {"tool": "b", "session": "sid"})
    assert st["session"] == {"tool": "b", "id": "sid"}
    st2 = {"history": []}
    kinds.note_run(st2, {})
    assert "session" not in st2


@pytest.mark.parametrize("name", ["work", "review", "answer", "meta"])
def test_processors_open_the_ticket_when_every_tool_is_paused(monkeypatch, capsys, name):
    calls = []
    monkeypatch.setattr(kinds, "set_status", lambda db, tid, status: calls.append((tid, status)))
    monkeypatch.setattr(
        kinds, "run_agent", lambda *a, **k: pytest.fail("a run started with every tool paused")
    )
    s = {"paused": _paused("pa", "pb"), "tickets": {}, "reviews": {}, "index": {}}
    rc = {"tools": ["a", "b"], "kind": name}
    i = {"id": "t1"}
    if name == "work":
        kinds.process_work("db", i, "r", rc, s)
    elif name == "review":
        s["reviews"]["db:t1"] = "t0"
        monkeypatch.setattr(kinds, "issue", lambda db, tid: {"id": tid})
        monkeypatch.setattr(kinds, "worktree", lambda *a: ("/nonexistent", "b"))
        kinds.process_review("db", i, "r", rc, s)
    elif name == "answer":
        monkeypatch.setattr(kinds, "q_by_ticket", lambda db, tid: {"db": "db", "blocks": "t0"})
        kinds.process_answer("db", i, "r", rc, s)
    else:
        kinds._process_meta("db", i, "r", rc, s, "plan")
    assert calls == [("t1", "open")]
    seen = capsys.readouterr()
    assert "t1: no available tool for role r" in seen.out + seen.err
    for st in s["tickets"].values():  # an entry created by tstate, untouched
        assert st["attempts"] == 0 and st["history"] == [] and "session" not in st
