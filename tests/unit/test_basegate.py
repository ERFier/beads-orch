"""The base gate's counter, trigger, bug text and feature (ADR-0175 Decisions 3 and 4)."""

from __future__ import annotations

import pytest

from beads_orch.app import basegate
from beads_orch.platform import hooks
from beads_orch.platform.config import C


@pytest.fixture
def repos(monkeypatch):
    cfg: dict = {"standalone_test_command": "true"}
    monkeypatch.setattr(C, "repos", {"db": cfg}, raising=False)
    return cfg


@pytest.mark.req("REQ-749")
def test_req749_count_keeps_the_last_fifty_ids_and_reset_clears(repos):
    state: dict = {}
    for n in range(60):
        basegate.count(state, "db", f"t{n}")
    e = state["base_gate"]["db"]
    assert e["count"] == 60 and e["since"] == [f"t{n}" for n in range(10, 60)]
    basegate.reset(state, "db", "abc")
    e = state["base_gate"]["db"]
    assert (e["count"], e["since"], e["last"]["commit"]) == (0, [], "abc")


@pytest.mark.req("REQ-749")
def test_req749_due_at_ten_by_default_and_a_missing_section_is_empty(repos):
    state: dict = {}
    assert not basegate.due(state, "db", basegate._every("db"))
    for n in range(10):
        assert not basegate.due(state, "db", 10)
        basegate.count(state, "db", f"t{n}")
    assert basegate.due(state, "db", 10) and basegate._every("db") == 10


@pytest.mark.req("REQ-749")
def test_req749_off_without_the_standalone_command(repos):
    del repos["standalone_test_command"]
    repos["base_gate_every"] = 3
    state: dict = {}
    for n in range(5):
        basegate.count(state, "db", f"t{n}")
    basegate.reset(state, "db", "abc")
    assert state == {} and basegate.due_dbs() == []


@pytest.mark.req("REQ-750")
def test_req750_bug_text_names_commit_tests_and_tickets_but_not_hostile_lines():
    out = "FAILED tests/unit/test_a.py::test_x - boom\nFAILED $(touch pwned) - x\n"
    title, desc = basegate.bug_text("develop", "0123456789abcdef", out, ["t1", "t2"])
    assert title == "Full gate fails on develop at 0123456789ab"
    assert "0123456789abcdef" in desc and "tests/unit/test_a.py::test_x" in desc
    assert "t1, t2" in desc and "$(touch pwned)" not in desc


@pytest.mark.req("REQ-751")
def test_req751_feature_listed_with_both_tunes_and_the_page():
    [f] = [x for x in hooks.builtin_features() if x.name == "gate-selection"]
    assert {"repos.*.standalone_test_command", "repos.*.base_gate_every"} <= set(f.tunes)
    assert f.docs == "docs/guide/how/gate-selection.md"


@pytest.mark.req("REQ-749")
def test_req749_reset_covered_drops_the_newest_included_and_older_keeps_later(repos):
    state: dict = {}
    for n in range(60):
        basegate.count(state, "db", f"t{n}", f"c{n}")
    basegate.reset_covered(state, "db", "g1", lambda c: c in {"c20", "c55"} or c == "c40")
    e = state["base_gate"]["db"]  # newest included is c55: t0..t55 go, also those beyond the cap
    assert (e["count"], e["since"]) == (4, ["t56", "t57", "t58", "t59"])
    assert e["commits"] == ["c56", "c57", "c58", "c59"]
    assert e["last"]["commit"] == "g1" and e["last"]["passed"] is True
    basegate.reset_covered(state, "db", "g2", lambda c: False, passed=False)
    e = state["base_gate"]["db"]  # none included: the count is kept
    assert e["count"] == 4 and e["last"]["commit"] == "g2" and e["last"]["passed"] is False
