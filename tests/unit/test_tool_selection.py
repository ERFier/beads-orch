"""The tool selection rule (ADR-0016 Decision 1): choose_tool, pick_tool and the processors' None path.

REQ-85, REQ-86, REQ-93: the rule never returns a name that is not listed and never raises.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from beads_orch.app.kinds import answer, plan, review, work
from beads_orch.app.kinds import common as kinds
from beads_orch.app.kinds.common import choose_tool, paused_providers, pick_tool
from beads_orch.app.loop import housekeeping, order
from beads_orch.core.units import QuestionRecord
from beads_orch.platform.config import C
from beads_orch.store.tickets import tickets

TOOLS = {
    "a": {"cmd": ["x"], "provider": "pa"},
    "b": {"cmd": ["x"], "provider": "pb"},
    "c": {"cmd": ["x"], "provider": "pc"},
}


@pytest.fixture(autouse=True)
def _tools(monkeypatch):
    monkeypatch.setattr(C, "tools", TOOLS, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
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
    rec = tickets({}).ticket("db", "t1")
    rec = kinds.note_run(rec, {"tool": "a"})
    assert rec.session == {"tool": "a", "id": None}
    rec = kinds.note_run(rec, {"tool": "b", "session": "sid"})
    assert rec.session == {"tool": "b", "id": "sid"}
    rec2 = tickets({}).ticket("db", "t2")
    assert kinds.note_run(rec2, {}).session is None


@pytest.mark.parametrize("name", ["work", "review", "answer", "meta"])
def test_processors_open_the_ticket_when_every_tool_is_paused(monkeypatch, capsys, name):
    calls = []
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.set_status",
        lambda db, tid, status: calls.append((tid, status)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.set_status", lambda db, tid, status: calls.append((tid, status))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.set_status",
        lambda db, tid, status: calls.append((tid, status)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.set_status", lambda db, tid, status: calls.append((tid, status))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.set_status", lambda db, tid, status: calls.append((tid, status))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.run_agent",
        lambda *a, **k: pytest.fail("a run started with every tool paused"),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.run_agent",
        lambda *a, **k: pytest.fail("a run started with every tool paused"),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.run_agent",
        lambda *a, **k: pytest.fail("a run started with every tool paused"),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.run_agent",
        lambda *a, **k: pytest.fail("a run started with every tool paused"),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.run_agent",
        lambda *a, **k: pytest.fail("a run started with every tool paused"),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.run_agent",
        lambda *a, **k: pytest.fail("a run started with every tool paused"),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.run_agent",
        lambda *a, **k: pytest.fail("a run started with every tool paused"),
    )
    s = {"paused": _paused("pa", "pb"), "tickets": {}, "reviews": {}, "index": {}}
    rc = {"tools": ["a", "b"], "kind": name}
    i = {"id": "t1"}
    if name == "work":
        work.process_work("db", i, "r", rc, s)
    elif name == "review":
        s["reviews"]["db:t1"] = "t0"
        monkeypatch.setattr("beads_orch.app.kinds.common.issue", lambda db, tid: {"id": tid})
        monkeypatch.setattr("beads_orch.app.kinds.review.issue", lambda db, tid: {"id": tid})
        monkeypatch.setattr("beads_orch.app.kinds.plan.issue", lambda db, tid: {"id": tid})
        monkeypatch.setattr("beads_orch.app.kinds.answer.issue", lambda db, tid: {"id": tid})
        monkeypatch.setattr("beads_orch.app.kinds.summary.issue", lambda db, tid: {"id": tid})
        monkeypatch.setattr("beads_orch.app.kinds.work.ticket_base", lambda *a: "main")
        monkeypatch.setattr("beads_orch.app.kinds.review.ticket_base", lambda *a: "main")
        monkeypatch.setattr("beads_orch.app.kinds.plan.ticket_base", lambda *a: "main")
        monkeypatch.setattr(
            "beads_orch.app.kinds.review.worktree", lambda *a, **k: ("/nonexistent", "b")
        )
        review.process_review("db", i, "r", rc, s)
    elif name == "answer":
        monkeypatch.setattr(
            "beads_orch.app.kinds.answer.question_repo",
            lambda: SimpleNamespace(
                of_ticket=lambda db, tid: QuestionRecord(
                    db="db", id="q-1", blocks="t0", question="?"
                )
            ),
        )
        answer.process_answer("db", i, "r", rc, s)
    else:
        plan._process_meta("db", i, "r", rc, s, "plan")
    assert calls == [("t1", "open")]
    seen = capsys.readouterr()
    assert "t1: no available tool for role r" in seen.out + seen.err
    for st in s["tickets"].values():  # an entry created by the repository, untouched
        assert st["attempts"] == 0 and st["history"] == [] and "session" not in st


@pytest.fixture
def _loop(monkeypatch):
    """`loop.next_ticket` over one ready ticket of role `r`, with no bd and no config file."""
    from beads_orch.app.loop import common as loop

    role = {"level": "repo", "kind": "work", "tools": ["a", "b"]}
    monkeypatch.setattr(C, "roles", {"r": role}, raising=False)
    monkeypatch.setattr("beads_orch.app.loop.order.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.loop.recovery.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.loop.merges.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.loop.order.ready", lambda db: [{"id": "t1"}])
    monkeypatch.setattr(
        "beads_orch.app.loop.order.issue", lambda db, tid: {"id": tid, "status": "open"}
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.issue", lambda db, tid: {"id": tid, "status": "open"}
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.recovery.issue", lambda db, tid: {"id": tid, "status": "open"}
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.issue", lambda db, tid: {"id": tid, "status": "open"}
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.run.issue", lambda db, tid: {"id": tid, "status": "open"}
    )
    monkeypatch.setattr("beads_orch.app.loop.order.role_of", lambda i: "r")
    monkeypatch.setattr("beads_orch.app.loop.recovery.role_of", lambda i: "r")
    monkeypatch.setattr("beads_orch.app.loop.order.labels", lambda i: [])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.labels", lambda i: [])
    monkeypatch.setattr("beads_orch.app.loop.recovery.labels", lambda i: [])
    monkeypatch.setattr("beads_orch.app.loop.merges.labels", lambda i: [])
    monkeypatch.setattr("beads_orch.app.loop.run.labels", lambda i: [])
    monkeypatch.setattr("beads_orch.app.loop.order.level_of", lambda db: "repo")
    monkeypatch.setattr("beads_orch.app.loop.order.is_epic", lambda i: True)
    monkeypatch.setattr(
        "beads_orch.app.loop.order.provider_of", lambda name: TOOLS[name]["provider"]
    )
    _patched = {}
    monkeypatch.setattr("beads_orch.app.loop.common._WAITING", _patched)
    monkeypatch.setattr("beads_orch.app.loop.order._WAITING", _patched)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping._WAITING", _patched)
    # The notifications of _expire_pauses depend on C.notify, which other test files set.
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.notify_event", lambda *a, **k: None)
    return loop, role


@pytest.mark.parametrize("kind", ["delegate", "openspec-archive"])
def test_an_agentless_ticket_dispatches_with_every_provider_paused(_loop, kind):
    loop, role = _loop
    role["kind"] = kind
    paused = frozenset({"pa", "pb"})
    db, i, name = order.next_ticket(paused, {"pa": "10:00", "pb": "11:00"})
    assert (db, i["id"], name) == ("db", "t1", "r")
    assert loop._WAITING == {}


def test_the_waiting_line_is_logged_again_only_after_the_provider_set_changes(_loop, capsys):
    loop, _ = _loop
    both, untils = frozenset({"pa", "pb"}), {"pa": "10:00", "pb": "11:00"}
    line = "waiting for pa until 10:00, pb until 11:00"

    def lines():
        return (capsys.readouterr().out).count(line)

    assert order.next_ticket(both, untils)[1] is None
    assert lines() == 1
    assert order.next_ticket(both, untils)[1] is None
    assert lines() == 0  # same set, same times: silent

    # `pa` expires: the entry for the pair is dropped, the ticket can run on `a`
    now = datetime.now(UTC)
    s = {"paused": {"pa": {"until": (now - timedelta(minutes=1)).isoformat(), "expired": False}}}
    housekeeping._expire_pauses(s, now)
    assert s["paused"]["pa"]["expired"] is True and loop._WAITING == {}
    resumed_output = capsys.readouterr().out
    assert (
        sum(
            line.startswith("[orch ") and line.endswith(" pa available again")
            for line in resumed_output.splitlines()
        )
        == 1
    )
    assert order.next_ticket(frozenset({"pb"}), {"pb": "11:00"})[1]["id"] == "t1"
    assert lines() == 0

    # `pa` is paused again: the set changed in between, so the line comes back once
    assert order.next_ticket(both, untils)[1] is None
    assert lines() == 1
    assert order.next_ticket(both, untils)[1] is None
    assert lines() == 0
    # a different end time of one provider is a change as well
    order.next_ticket(both, {"pa": "10:00", "pb": "12:00"})
    assert capsys.readouterr().out.count("pa until 10:00, pb until 12:00") == 1


def test_an_unrelated_expiry_keeps_the_waiting_line_quiet(_loop, capsys):
    loop, _ = _loop
    both, untils = frozenset({"pa", "pb"}), {"pa": "10:00", "pb": "11:00"}
    order.next_ticket(both, untils)
    capsys.readouterr()
    now = datetime.now(UTC)
    s = {"paused": {"pz": {"until": (now - timedelta(minutes=1)).isoformat(), "expired": False}}}
    housekeeping._expire_pauses(s, now)
    order.next_ticket(both, untils)
    assert "waiting for" not in capsys.readouterr().out


# ---- model tiers (ADR-0088 Decision 4) ----

TIER_TOOLS = {
    "claude-haiku": {
        "cmd": ["claude"],
        "provider": "anthropic",
        "family": "claude",
        "model": "haiku",
        "tier": "small",
    },
    "codex-luna": {"cmd": ["codex"], "provider": "openai", "tier": "small"},
    "claude-sonnet": {"cmd": ["claude"], "provider": "anthropic", "tier": "standard"},
    "qwen": {"cmd": ["opencode", "run"], "provider": "local", "tier": "small"},
}


@pytest.fixture
def _tiers(monkeypatch):
    from beads_orch.platform import util

    monkeypatch.setattr(C, "tools", TIER_TOOLS, raising=False)
    monkeypatch.setattr(kinds, "provider_of", lambda name: TIER_TOOLS[name]["provider"])
    present = {"claude", "codex"}
    monkeypatch.setattr(util, "program_path", lambda p: f"/bin/{p}" if p in present else None)
    return present


SIMPLE = {"kind": "work", "tier": "small", "tools": []}


def _pick(rc, *paused, last=None):
    s: dict = {"paused": _paused(*paused)}
    if last:
        s["tickets"] = {"db:t1": {"session": {"tool": last, "id": None}}}
    return pick_tool(s, "db", "t1", rc)


def test_req456_tier_only(_tiers):
    rc = {"kind": "work", "tier": "small"}
    assert _pick(rc) == "claude-haiku"
    assert _pick(rc, "anthropic") == "codex-luna"


def test_req456_listed_tool_preferred(_tiers):
    rc = {"kind": "work", "tier": "small", "tools": ["codex-luna"]}
    assert _pick(rc) == "codex-luna"
    assert _pick(rc, "openai") == "claude-haiku"


def test_req456_local_model_used_when_installed(_tiers):
    rc = {"kind": "work", "tier": "small", "tools": ["qwen"]}
    assert kinds.usable_tools(rc)[0] == "qwen"  # listed: never skipped for its program
    rc = {"kind": "work", "tier": "small"}
    C.tools = {"qwen": TIER_TOOLS["qwen"], **TIER_TOOLS}
    assert _pick(rc) == "claude-haiku"  # derived, program missing
    _tiers.add("opencode")  # installed now, no reload
    assert _pick(rc) == "qwen"


def test_req456_no_higher_tier_for_work_roles(_tiers):
    rc = {"kind": "work", "tier": "small"}
    assert _pick(rc, "anthropic", "openai") is None


def test_req456_derived_tool_after_a_switch(_tiers, capsys):
    rc = {"kind": "work", "tier": "small"}
    s = {
        "paused": _paused("anthropic"),
        "tickets": {"db:t1": {"session": {"tool": "claude-haiku", "id": None}}},
    }
    assert kinds._select_tool(s, "db", "t1", "r", rc) == "codex-luna"
    seen = capsys.readouterr()
    assert "switching claude-haiku → codex-luna" in seen.out + seen.err


def test_a_listed_tool_with_a_missing_program_is_still_returned(_tiers):
    _tiers.clear()
    assert _pick({"kind": "work", "tools": ["claude-haiku"]}) == "claude-haiku"
    assert _pick({"kind": "work", "tier": "small", "tools": ["claude-haiku"]}) == "claude-haiku"
    assert kinds.usable_tools({"kind": "work", "tools": ["qwen", "codex-luna"]}) == [
        "qwen",
        "codex-luna",
    ]


def test_req456_tier_in_the_start_line(_tiers, monkeypatch):
    from beads_orch.adapters import agents as adapters_agents
    from beads_orch.adapters import strategies

    monkeypatch.setattr(strategies, "family_of", lambda t: TIER_TOOLS[t].get("family"))

    class S:
        sessions = False

    text = adapters_agents._starting("claude-haiku", S, "")
    assert "claude-haiku" in text and "haiku" in text and "tier small" in text
    assert adapters_agents._starting("codex-luna", S, "") == "starting codex-luna tier small"


def test_req456_a_role_with_no_usable_tool_waits_until_the_program_appears(
    _loop, monkeypatch, capsys
):
    from beads_orch.platform import util

    loop, role = _loop
    present: set[str] = set()
    only = {"a": {"cmd": ["opencode"], "provider": "pa", "tier": "small"}}
    monkeypatch.setattr(C, "tools", {**TOOLS, **only}, raising=False)
    monkeypatch.setattr(util, "program_path", lambda p: f"/bin/{p}" if p in present else None)
    _patched = set()
    monkeypatch.setattr("beads_orch.app.loop.common._NO_PROGRAM", _patched)
    monkeypatch.setattr("beads_orch.app.loop.order._NO_PROGRAM", _patched)
    role.pop("tools", None)
    role.update({"kind": "work", "tier": "small"})
    assert order.next_ticket(frozenset(), {})[1] is None
    assert capsys.readouterr().out.count("waiting for a program of role r: opencode") == 1
    assert order.next_ticket(frozenset(), {})[1] is None
    assert "waiting for a program" not in capsys.readouterr().out
    present.add("opencode")  # installed now, no reload
    assert order.next_ticket(frozenset(), {})[1]["id"] == "t1"


# ---- budget in the tool choice (ADR-0107 Decision 6) ----

CORE = 15000  # tokens: above the budget of a 128000 window (12800), below that of 1000000


@pytest.fixture
def _windows(_tiers, monkeypatch):
    for name, window in (
        ("claude-haiku", 128000),
        ("codex-luna", 128000),
        ("qwen", 128000),
        ("claude-sonnet", 1000000),
    ):
        monkeypatch.setitem(TIER_TOOLS[name], "context_tokens", window)
    calls: list = []
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.needs_human",
        lambda db, tid, why: calls.append(("nh", tid, why)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.needs_human", lambda db, tid, why: calls.append(("nh", tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.needs_human",
        lambda db, tid, why: calls.append(("nh", tid, why)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.needs_human", lambda db, tid, why: calls.append(("nh", tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.needs_human",
        lambda db, tid, why: calls.append(("nh", tid, why)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.needs_human", lambda db, tid, why: calls.append(("nh", tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.delegate.needs_human",
        lambda db, tid, why: calls.append(("nh", tid, why)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.needs_human",
        lambda db, tid, why: calls.append(("nh", tid, why)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.set_status",
        lambda db, tid, st: calls.append(("status", tid, st)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.set_status",
        lambda db, tid, st: calls.append(("status", tid, st)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.set_status",
        lambda db, tid, st: calls.append(("status", tid, st)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.set_status",
        lambda db, tid, st: calls.append(("status", tid, st)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.set_status",
        lambda db, tid, st: calls.append(("status", tid, st)),
    )
    yield calls
    for name in TIER_TOOLS:
        TIER_TOOLS[name].pop("context_tokens", None)


def test_req529_larger_window_in_the_list(_windows, capsys):
    rc = {"kind": "work", "tools": ["claude-haiku", "claude-sonnet"]}
    assert kinds._select_tool({}, "db", "t1", "impl-x", rc, core_tokens=CORE) == "claude-sonnet"
    seen = capsys.readouterr()
    line = next(x for x in (seen.out + seen.err).splitlines() if "switching" in x)
    assert "claude-haiku" in line and "claude-sonnet" in line and "budget" in line
    assert _windows == []
    # without core_tokens the choice is today's
    assert kinds._select_tool({}, "db", "t1", "impl-x", rc) == "claude-haiku"


def test_req529_no_higher_tier(_windows):
    rc = {"kind": "work", "tier": "small", "tools": []}
    assert kinds._select_tool({}, "db", "t1", "impl-simple", rc, core_tokens=CORE) is None
    assert [c[0] for c in _windows] == ["nh", "status"]
    why = _windows[0][2]
    # first of the tied largest budgets; never the standard tool
    assert why == (
        "ticket context 58.6 KiB over the budget 50 KiB of tool claude-haiku; "
        "split or compact the ticket"
    )
    assert _windows[1] == ("status", "t1", "open")


def test_req529_fitting_tool_paused(_windows, capsys):
    s = {"paused": _paused("anthropic")}
    rc = {"kind": "work", "tools": ["claude-haiku", "claude-sonnet"]}
    assert kinds._select_tool(s, "db", "t1", "r", rc, core_tokens=CORE) is None
    assert _windows == [("status", "t1", "open")]  # waits, no needs-human
    assert "no available tool for role r" in capsys.readouterr().out
    assert "paused" in s and set(s["paused"]) == {"anthropic"}


def test_req529_review_floor_and_family_among_fitting_tools(_windows, monkeypatch):
    monkeypatch.setitem(TIER_TOOLS["codex-luna"], "tier", "standard")
    monkeypatch.setitem(TIER_TOOLS["codex-luna"], "context_tokens", 1000000)
    rc = {"kind": "review", "tools": ["claude-haiku", "codex-luna", "claude-sonnet"]}
    pick = kinds._select_tool
    # floor standard: haiku is below the floor and too small anyway
    assert pick({}, "db", "r1", "rev", rc, floor="standard", core_tokens=CORE) == "codex-luna"
    # outside the claude family: only codex-luna remains among the fitting tools
    got = pick({}, "db", "r1", "rev", rc, avoid_family="claude", core_tokens=CORE)
    assert got == "codex-luna"


def _boom(*a, **k):
    raise AssertionError("must not be reached")


def test_req529_estimation_failure_selects_and_claims_nothing(_windows, monkeypatch):
    def broken(*a, **k):
        raise ValueError("no prompt")

    monkeypatch.setattr(C, "snap", "/snap", raising=False)
    monkeypatch.setattr("beads_orch.app.kinds.common.work_prompt_parts", broken)
    monkeypatch.setattr("beads_orch.app.kinds.work.work_prompt_parts", broken)
    monkeypatch.setattr("beads_orch.app.kinds.work.ticket_base", lambda *a, **k: "develop")
    monkeypatch.setattr("beads_orch.app.kinds.review.ticket_base", lambda *a, **k: "develop")
    monkeypatch.setattr("beads_orch.app.kinds.plan.ticket_base", lambda *a, **k: "develop")
    monkeypatch.setattr("beads_orch.app.kinds.common._select_tool", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.rank._select_tool", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.work.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.review.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.plan.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.answer.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.rank.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.work.ticket_worktree", _boom)
    rc = {"kind": "work", "tools": ["claude-haiku", "claude-sonnet"]}
    work.process_work("db", {"id": "t1"}, "impl-x", rc, {})
    assert [c[:2] for c in _windows] == [("nh", "t1"), ("status", "t1")]
    assert "could not be estimated" in _windows[0][2]


def test_req529_replan_core_includes_the_kept_ref(_windows, monkeypatch):
    seen: dict = {}

    def parts(*a, **k):
        seen["kept"] = k.get("kept")
        raise ValueError("stop here")

    monkeypatch.setattr(C, "snap", "/snap", raising=False)
    monkeypatch.setattr(plan, "meta_prompt_parts", parts)
    monkeypatch.setattr("beads_orch.app.kinds.work.ticket_base", lambda *a, **k: "develop")
    monkeypatch.setattr("beads_orch.app.kinds.review.ticket_base", lambda *a, **k: "develop")
    monkeypatch.setattr("beads_orch.app.kinds.plan.ticket_base", lambda *a, **k: "develop")
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.keep_replanned", lambda *a, **k: "refs/orch/replanned/t1/1"
    )
    monkeypatch.setattr("beads_orch.adapters.specs.spec_ref", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.review.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.plan.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.answer.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.rank.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.claimed", _boom)
    s: dict = {}
    tickets(s).put(tickets(s).ticket("db", "t1").evolve(branch="b"))
    plan._process_meta("db", {"id": "t1"}, "planner", {"tools": ["claude-sonnet"]}, s, "replan")
    assert seen["kept"] == "refs/orch/replanned/t1/1"
    assert _windows[0][0] == "nh"  # refused before any claim


def test_req529_review_core_includes_the_merge_resolution(_windows, monkeypatch):
    seen: dict = {}

    def parts(*a, **k):
        seen["resolution"] = k.get("merge_resolution")
        raise ValueError("stop here")

    impl = {"id": "t1"}
    monkeypatch.setattr(C, "snap", "/snap", raising=False)
    monkeypatch.setattr(review, "_review_parts", parts)
    monkeypatch.setattr(review, "merge_resolution_section", lambda *a, **k: "## Merge resolution\n")
    monkeypatch.setattr("beads_orch.app.shared.adopt", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.common.issue", lambda db, tid: impl)
    monkeypatch.setattr("beads_orch.app.kinds.review.issue", lambda db, tid: impl)
    monkeypatch.setattr("beads_orch.app.kinds.plan.issue", lambda db, tid: impl)
    monkeypatch.setattr("beads_orch.app.kinds.answer.issue", lambda db, tid: impl)
    monkeypatch.setattr("beads_orch.app.kinds.summary.issue", lambda db, tid: impl)
    monkeypatch.setattr("beads_orch.app.kinds.work.ticket_base", lambda *a, **k: "develop")
    monkeypatch.setattr("beads_orch.app.kinds.review.ticket_base", lambda *a, **k: "develop")
    monkeypatch.setattr("beads_orch.app.kinds.plan.ticket_base", lambda *a, **k: "develop")
    monkeypatch.setattr("beads_orch.app.kinds.review.worktree", lambda *a, **k: ("/wt", "br"))
    monkeypatch.setattr("beads_orch.app.kinds.work.ensure_base", lambda *a, **k: ("ok", []))
    monkeypatch.setattr("beads_orch.app.kinds.review.ensure_base", lambda *a, **k: ("ok", []))
    monkeypatch.setattr("beads_orch.app.kinds.review.foreign_commits", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.common._reset_checkout", lambda p: None)
    monkeypatch.setattr("beads_orch.app.kinds.review._reset_checkout", lambda p: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.review.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.plan.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.answer.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.rank.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.claimed", _boom)
    s = {"reviews": {"db:r1": "t1"}}
    review.process_review("db", {"id": "r1"}, "rev", {"tools": ["claude-sonnet"]}, s)
    assert seen["resolution"] == "## Merge resolution\n"
    assert _windows[0][0] == "nh"


def _all_paused_work(monkeypatch, parts):
    monkeypatch.setattr(C, "snap", "/snap", raising=False)
    monkeypatch.setattr("beads_orch.app.kinds.common.work_prompt_parts", parts)
    monkeypatch.setattr("beads_orch.app.kinds.work.work_prompt_parts", parts)
    monkeypatch.setattr("beads_orch.app.kinds.work.ticket_base", lambda *a, **k: "develop")
    monkeypatch.setattr("beads_orch.app.kinds.review.ticket_base", lambda *a, **k: "develop")
    monkeypatch.setattr("beads_orch.app.kinds.plan.ticket_base", lambda *a, **k: "develop")
    monkeypatch.setattr("beads_orch.app.kinds.work.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.review.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.plan.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.answer.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.rank.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.claimed", _boom)
    monkeypatch.setattr("beads_orch.app.kinds.work.ticket_worktree", _boom)
    s = {"paused": {**_paused("anthropic"), **_paused("openai")}}
    rc = {"kind": "work", "tools": ["claude-haiku", "codex-luna"]}
    return s, rc


def test_req529_all_paused_and_none_fits_needs_human(_windows, monkeypatch, capsys):
    from beads_orch.core import budget as core_budget

    monkeypatch.setattr(core_budget, "core_tokens", lambda parts, tid: CORE)
    s, rc = _all_paused_work(monkeypatch, lambda *a, **k: [])
    before = dict(s["paused"])
    work.process_work("db", {"id": "t1"}, "impl-x", rc, s)
    assert [c[:2] for c in _windows] == [("nh", "t1"), ("status", "t1")]
    assert _windows[0][2] == (
        "ticket context 58.6 KiB over the budget 50 KiB of tool claude-haiku; "
        "split or compact the ticket"
    )
    seen = capsys.readouterr()
    assert "no available tool" not in seen.out + seen.err
    assert s["paused"] == before


def test_req529_all_paused_estimation_failure_waits(_windows, monkeypatch, capsys):
    def broken(*a, **k):
        raise ValueError("no prompt")

    s, rc = _all_paused_work(monkeypatch, broken)
    work.process_work("db", {"id": "t1"}, "impl-x", rc, s)
    assert _windows == [("status", "t1", "open")]
    assert "no available tool for role impl-x" in capsys.readouterr().out
