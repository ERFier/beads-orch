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


CORRUPT = [
    {"count": "x", "since": "abc", "commits": 5},
    {"count": True, "since": [1, None, "a"], "commits": {"a": 1}},
    {"count": -4, "since": None, "commits": ["c"]},
    {"count": 2.5, "since": ["a", "b"], "commits": ["c"]},
    [],
    "oops",
]


@pytest.mark.req("REQ-749")
@pytest.mark.parametrize("entry", CORRUPT, ids=range(len(CORRUPT)))
def test_req749_a_corrupt_state_section_is_counted_on_and_never_raises(repos, entry):
    for state in ({"base_gate": {"db": entry}}, {"base_gate": entry}):
        assert isinstance(basegate.due(state, "db", 1), bool)  # reads never raise
        for n in range(55):
            basegate.count(state, "db", f"t{n}", f"c{n}")
        e = state["base_gate"]["db"]
        assert isinstance(e["count"], int) and not isinstance(e["count"], bool)
        assert len(e["since"]) == 50 and e["since"][-1] == "t54"
        assert all(isinstance(x, str) for x in e["since"] + e["commits"])
        assert len(e["commits"]) == len(e["since"])


@pytest.mark.req("REQ-749")
def test_req749_a_corrupt_state_file_stops_nothing(repos, monkeypatch):
    monkeypatch.setattr(basegate, "log", lambda *a: None)
    monkeypatch.setattr(basegate, "load_state", lambda: {"base_gate": {"db": {"since": "s"}}})
    assert basegate.due_dbs() == []
    basegate.run_due()  # not due: nothing runs, nothing raises
    monkeypatch.setattr(basegate, "load_state", lambda: 7)  # not even a dict
    assert basegate.due_dbs() == []
    basegate.run_due()


@pytest.mark.req("REQ-750")
def test_req750_hostile_ids_stay_data_in_the_bug_text():
    hostile = ["t1; touch pwned", "$(touch pwned)", "`id`", "-rf", "a\nb"]
    title, desc = basegate.bug_text("feat/$(x);`y`", "c" * 40, "", hostile)
    assert "names not found" in desc and title.startswith("Full gate fails on feat/$(x);`y` at ")
    assert all(x in desc for x in hostile[:4])


@pytest.mark.req("REQ-750")
def test_req750_bug_text_has_no_gate_output_beyond_test_ids():
    out = "FAILED tests/unit/test_a.py::test_x - SECRET-TOKEN-123\nTraceback: SECRET-LINE-456\n"
    title, desc = basegate.bug_text("develop", "c" * 40, out, ["t2"])
    assert "tests/unit/test_a.py::test_x" in desc
    assert "SECRET" not in desc and "SECRET" not in title and "Traceback" not in desc


@pytest.mark.req("REQ-750")
def test_req750_a_closed_base_gate_bug_no_longer_blocks_a_new_one(monkeypatch):
    open_rows: list[dict] = [{"id": "bug-1", "labels": ["base-gate"]}]
    made: list[tuple] = []
    monkeypatch.setattr(basegate, "log", lambda *a: None)
    monkeypatch.setattr(basegate, "open_issues", lambda db: open_rows)
    monkeypatch.setattr(basegate, "has_label", lambda db, x, lb: lb in x["labels"])
    monkeypatch.setattr(basegate, "ensure_ticket", lambda *a, **kw: made.append((a, kw)) or "bug-2")
    assert basegate.file_bug("db", "develop", "c" * 40, "", ["t1"]) is None
    assert made == []  # still open: no second bug
    open_rows.clear()  # the bug was closed
    assert basegate.file_bug("db", "develop", "d" * 40, "", ["t2"]) == "bug-2"
    [(args, kw)] = made
    assert args[4] == ["base-gate"] and args[5] == 1 and kw == {"itype": "bug"}
